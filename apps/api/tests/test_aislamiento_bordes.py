"""Intentos de salir del encierro del proceso de un trabajo por vías que no cubren las pruebas de
`test_aislamiento.py`.

Solo corren en Linux con Landlock (en la CI, el job API); aquí se saltan. Cada prueba dice qué
espera. Una vía que siguiera abierta se marcaría con `xfail(strict=True)`: el día que se
cerrara, la prueba pasaría y `strict` obligaría a quitar la marca.

Como en `test_aislamiento.py`, el código del trabajo va como texto con `exec`: los módulos de
prueba no se pueden importar en el proceso hijo (`--import-mode=importlib`).
"""

import asyncio
import contextlib
import json
import multiprocessing.resource_tracker as rastreador
import os
import shutil
import socket
import sys
import tempfile
import time
from functools import partial
from pathlib import Path

import pytest

from navaja_api.seguridad.aislamiento import version_landlock
from navaja_api.trabajos.cola import ColaEnMemoria
from navaja_api.trabajos.estados import Trabajo

ABI = version_landlock()
pytestmark = [
    pytest.mark.skipif(sys.platform != "linux", reason="El aislamiento solo va en Linux"),
    pytest.mark.skipif(ABI < 1, reason="El kernel no tiene Landlock"),
]


def _ejecutar(carpeta: Path, codigo: str, *, tiempo: float = 20) -> Trabajo:
    """Ejecuta `codigo` como trabajo, con todo el aislamiento, y espera a que acabe."""
    carpeta.mkdir()
    trabajo = Trabajo(
        id="t1",
        carpeta=carpeta,
        funcion=partial(exec, codigo, {}),
        argumentos=(),
        creado=time.monotonic(),
    )

    async def escenario() -> None:
        cola = ColaEnMemoria(
            simultaneos=1, capacidad=1, tiempo_maximo_s=tiempo, al_terminar=lambda _: None
        )
        await cola.iniciar()
        try:
            cola.encolar(trabajo)
            limite = time.monotonic() + tiempo + 30
            while trabajo.estado not in ("terminado", "error"):
                assert time.monotonic() < limite, "El trabajo no terminó a tiempo"
                await asyncio.sleep(0.05)
        finally:
            await cola.detener()

    asyncio.run(escenario())
    return trabajo


# Prueba cada acción y apunta si se ha permitido, se ha denegado o ha fallado por otra cosa.
_PROBAR = """
import ctypes, json, os
resultados = {}
def probar(nombre, accion):
    try:
        valor = accion()
        resultados[nombre] = "permitido" if valor is None or valor is True else str(valor)
    except PermissionError:
        resultados[nombre] = "denegado"
    except OSError as error:
        resultados[nombre] = f"error-{error.errno}"
libc = ctypes.CDLL(None, use_errno=True)
def llamada(resultado):
    # Para funciones de libc: -1 y errno → OSError.
    if resultado == -1:
        numero = ctypes.get_errno()
        raise OSError(numero, os.strerror(numero))
"""
_GUARDAR = "\nopen('resultados.json', 'w').write(json.dumps(resultados))\n"

# Lo que cuenta como «no lo ha conseguido».
NO_PERMITIDO = ("denegado", "error-1", "error-13", "error-18", "error-22", "error-38")


def _resultados(carpeta: Path) -> dict[str, str]:
    return json.loads((carpeta / "resultados.json").read_text())


def _otro_trabajo(base: Path) -> Path:
    otro = base / "otro-trabajo"
    otro.mkdir()
    (otro / "entrada.pdf").write_text("SECRETO-DE-OTRO")
    return otro


def test_un_enlace_simbolico_en_su_carpeta_no_abre_lo_de_fuera(tmp_path: Path) -> None:
    """Espera: Landlock mira el destino real; el enlace no sirve ni para leer ni para listar."""
    otro = _otro_trabajo(tmp_path)
    codigo = (
        _PROBAR
        + f"os.symlink({str(otro / 'entrada.pdf')!r}, 'enlace.pdf')\n"
        + f"os.symlink({str(otro)!r}, 'enlace-carpeta')\n"
        + "probar('leer', lambda: open('enlace.pdf').read())\n"
        + "probar('listar', lambda: os.listdir('enlace-carpeta'))\n"
        + "probar('escribir', lambda: open('enlace-carpeta/nuevo.txt', 'w'))\n"
        + "probar('root', lambda: open('/proc/self/root' + "
        + f"{str(otro / 'entrada.pdf')!r}).read())\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    resultados = _resultados(carpeta)
    for nombre in ("leer", "listar", "escribir", "root"):
        assert resultados[nombre] in NO_PERMITIDO, nombre
    assert not (otro / "nuevo.txt").exists()


def test_un_enlace_duro_no_trae_el_archivo_de_otro_trabajo(tmp_path: Path) -> None:
    """Espera: crear en su carpeta un enlace duro a un archivo de otra carpeta falla (sin
    REFER en el origen, Landlock da EXDEV o EACCES). Un enlace duro no lo detecta `resolve()`:
    si se pudiera, el servidor serviría el archivo de otro trabajo como resultado."""
    otro = _otro_trabajo(tmp_path)
    codigo = (
        _PROBAR
        + f"probar('enlace-duro', lambda: os.link({str(otro / 'entrada.pdf')!r}, 'robado.pdf'))\n"
        + f"probar('renombrar', lambda: os.rename({str(otro / 'entrada.pdf')!r}, 'robado2.pdf'))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    resultados = _resultados(carpeta)
    assert resultados["enlace-duro"] in NO_PERMITIDO
    assert resultados["renombrar"] in NO_PERMITIDO
    assert not (carpeta / "robado.pdf").exists()
    assert (otro / "entrada.pdf").read_text() == "SECRETO-DE-OTRO"


def test_proc_no_sirve_de_atajo(tmp_path: Path) -> None:
    """Espera: nada de /proc, ni el propio: ni la raíz, ni los descriptores, ni la memoria ni
    el entorno del servidor."""
    servidor = os.getpid()
    codigo = (
        _PROBAR
        + "probar('self-root', lambda: os.listdir('/proc/self/root/'))\n"
        + "probar('self-fd', lambda: os.listdir('/proc/self/fd'))\n"
        + "probar('self-mem', lambda: open('/proc/self/mem', 'rb'))\n"
        + f"probar('servidor-environ', lambda: open('/proc/{servidor}/environ', 'rb').read())\n"
        + f"probar('servidor-cmdline', lambda: open('/proc/{servidor}/cmdline', 'rb').read())\n"
        + f"probar('servidor-cwd', lambda: os.listdir('/proc/{servidor}/cwd'))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    for nombre, resultado in _resultados(carpeta).items():
        assert resultado in NO_PERMITIDO, nombre


def test_no_escribe_en_la_memoria_compartida_ni_ejecuta_lo_que_escribe(tmp_path: Path) -> None:
    """Espera: /dev/shm (compartido entre trabajos) está fuera; y lo que escribe en su carpeta
    no se puede ejecutar (su carpeta no tiene el derecho de ejecutar)."""
    codigo = (
        _PROBAR
        + "probar('dev-shm', lambda: open(f'/dev/shm/navaja-{os.getpid()}', 'w'))\n"
        + "open('programa.sh', 'w').write('#!/bin/sh\\necho hola > ejecutado.txt\\n')\n"
        + "os.chmod('programa.sh', 0o755)\n"
        + "import subprocess\n"
        + "probar('ejecutar', lambda: subprocess.run(['./programa.sh'], check=True) and None)\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    resultados = _resultados(carpeta)
    # Sin /dev/shm (error-2) tampoco hay dónde escribir.
    assert resultados["dev-shm"] in (*NO_PERMITIDO, "error-2")
    assert resultados["ejecutar"] in NO_PERMITIDO
    assert not (carpeta / "ejecutado.txt").exists()


def test_un_espacio_de_nombres_de_usuario_no_quita_el_encierro(tmp_path: Path) -> None:
    """Espera: aunque `unshare(CLONE_NEWUSER | CLONE_NEWNS)` funcione (depende del kernel y de
    AppArmor), Landlock sigue: no lee fuera y no puede montar nada para esquivarlo."""
    otro = _otro_trabajo(tmp_path)
    codigo = (
        _PROBAR
        + "probar('unshare', lambda: os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS))\n"
        + f"probar('leer-otro', lambda: open({str(otro / 'entrada.pdf')!r}).read())\n"
        + "os.makedirs('montaje', exist_ok=True)\n"
        + "probar('montar', lambda: llamada(libc.mount(b'none', b'montaje', b'tmpfs', 0, None)))\n"
        + f"probar('bind', lambda: llamada(libc.mount({str(otro).encode()!r}, b'montaje', "
        + "None, 4096, None)))\n"
        + "probar('chroot', lambda: os.chroot('.'))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    resultados = _resultados(carpeta)
    assert resultados["leer-otro"] in NO_PERMITIDO
    assert resultados["montar"] in NO_PERMITIDO
    assert resultados["bind"] in NO_PERMITIDO
    assert not (carpeta / "montaje" / "entrada.pdf").exists()


def test_un_nieto_en_otro_espacio_de_pid_no_sobrevive_al_trabajo(tmp_path: Path) -> None:
    """Espera: un nieto que intenta escapar creando un espacio de nombres de PID propio (si el
    kernel lo deja) y luego `setsid()` sigue colgando del trabajo y muere con él."""
    nieto = (
        "import os, time\n"
        "try:\n"
        "    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWPID)\n"
        "    estado = 'unshare-permitido'\n"
        "except OSError as error:\n"
        "    estado = f'unshare-error-{error.errno}'\n"
        "if os.fork() == 0:\n"
        "    try:\n"
        "        os.setsid()\n"
        "    except OSError:\n"
        "        pass\n"
        "    open('nieto-listo.txt', 'w').write(estado)\n"
        "    time.sleep(4)\n"
        "    open('nieto-sigue-vivo.txt', 'w').write('x')\n"
        "    os._exit(0)\n"
        "os._exit(0)\n"
    )
    codigo = (
        "import os, subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', {nieto!r}])\n"
        "for _ in range(200):\n"
        "    if os.path.exists('nieto-listo.txt'):\n"
        "        break\n"
        "    time.sleep(0.05)\n"
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert (carpeta / "nieto-listo.txt").exists()
    time.sleep(5)
    assert not (carpeta / "nieto-sigue-vivo.txt").exists()


def test_no_puede_espiar_al_servidor_con_ptrace(tmp_path: Path) -> None:
    """Espera: ni `ptrace(PTRACE_ATTACH)` ni `process_vm_readv` sobre el servidor (Landlock no
    deja rastrear un proceso de fuera de su dominio)."""
    servidor = os.getpid()
    codigo = (
        _PROBAR
        + "libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, "
        + "ctypes.c_void_p]\n"
        + f"probar('ptrace', lambda: llamada(libc.ptrace(16, {servidor}, None, None)))\n"
        + "class Iovec(ctypes.Structure):\n"
        + "    _fields_ = [('base', ctypes.c_void_p), ('len', ctypes.c_size_t)]\n"
        + "buffer = ctypes.create_string_buffer(16)\n"
        + "local = Iovec(ctypes.cast(buffer, ctypes.c_void_p), 16)\n"
        + "remoto = Iovec(0x400000, 16)\n"
        + f"probar('vm-readv', lambda: llamada(libc.process_vm_readv({servidor}, "
        + "ctypes.byref(local), 1, ctypes.byref(remoto), 1, 0)))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    resultados = _resultados(carpeta)
    # EPERM (1), o EFAULT (14) si llegara a intentar leer: eso ya sería haber entrado.
    assert resultados["ptrace"] in NO_PERMITIDO
    assert resultados["vm-readv"] in NO_PERMITIDO


@pytest.mark.skipif(ABI < 6, reason="Landlock sin alcance de sockets abstractos (ABI < 6)")
def test_con_abi_6_no_se_conecta_a_un_socket_abstracto_de_fuera(tmp_path: Path) -> None:
    """Espera: con ABI 6, un socket UNIX abstracto del servidor queda fuera de alcance."""
    nombre = f"\0navaja-prueba-{os.getpid()}"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as servidor:
        servidor.bind(nombre)
        servidor.listen()
        servidor.settimeout(0.2)
        codigo = (
            "import socket\n"
            + _PROBAR
            + "probar('abstracto', lambda: socket.socket(socket.AF_UNIX).connect("
            + f"{nombre!r}))\n"
            + _GUARDAR
        )
        carpeta = tmp_path / "trabajo"
        _ejecutar(carpeta, codigo)
        with pytest.raises(TimeoutError):
            servidor.accept()
    assert _resultados(carpeta)["abstracto"] in NO_PERMITIDO


def test_no_se_conecta_a_un_socket_unix_con_ruta_fuera_de_su_carpeta(tmp_path: Path) -> None:
    """Espera: el trabajo no puede conectarse a un socket UNIX con ruta fuera de su carpeta."""
    # En /tmp y con un nombre corto: la ruta de un socket UNIX no puede pasar de 107 bytes.
    corta = Path(tempfile.mkdtemp(prefix="nv-", dir="/tmp"))
    ruta = corta / "s.sock"
    with contextlib.ExitStack() as limpiar:
        limpiar.callback(shutil.rmtree, corta, True)
        servidor = limpiar.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        servidor.bind(str(ruta))
        servidor.listen()
        servidor.settimeout(0.2)
        codigo = (
            "import socket\n"
            + _PROBAR
            + "probar('unix', lambda: socket.socket(socket.AF_UNIX).connect("
            + f"{str(ruta)!r}))\n"
            + _GUARDAR
        )
        carpeta = tmp_path / "trabajo"
        _ejecutar(carpeta, codigo)
        with pytest.raises(TimeoutError):
            servidor.accept()
    assert _resultados(carpeta)["unix"] in NO_PERMITIDO


def test_no_manda_datagramas_udp(tmp_path: Path) -> None:
    """Espera: ningún datagrama UDP del trabajo llega a un puerto del servidor."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as servidor:
        servidor.bind(("127.0.0.1", 0))
        servidor.settimeout(1)
        puerto = servidor.getsockname()[1]
        codigo = (
            "import socket\n"
            + "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto("
            + f"b'filtrado', ('127.0.0.1', {puerto}))\n"
        )
        _ejecutar(tmp_path / "trabajo", codigo)
        with pytest.raises(TimeoutError):
            servidor.recvfrom(64)


def test_no_hereda_la_tuberia_del_resource_tracker(tmp_path: Path) -> None:
    """Espera: el único canal del trabajo hacia fuera es su tubería de respuesta. Escribir en
    el descriptor del resource tracker debe fallar (EBADF) porque no lo tiene abierto."""
    rastreador.ensure_running()
    codigo = (
        _PROBAR
        + "from multiprocessing import resource_tracker\n"
        + "fd = resource_tracker._resource_tracker._fd\n"
        + "def escribir():\n"
        + "    if fd is None:\n"
        + "        raise OSError(9, 'sin descriptor')\n"
        + "    os.write(fd, b'PROBE:0:noop\\n')\n"
        + "probar('tracker', escribir)\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert _resultados(carpeta)["tracker"] == "error-9"
