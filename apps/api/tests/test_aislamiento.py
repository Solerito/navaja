"""Aislamiento del proceso de cada trabajo: Landlock, seccomp y descendientes que no escapan.

Las pruebas de verdad solo corren en Linux (en Windows se saltan, como las de los límites). En
la CI (variable `CI`), el kernel debe tener Landlock con ABI 6: si no, falla
`test_en_la_ci_el_kernel_tiene_landlock_con_abi_6` (en `test_arranque_landlock.py`).

El código de los trabajos va como texto con `exec` y un diccionario propio de globales: los
módulos de prueba no se pueden importar en el proceso hijo (`--import-mode=importlib`).
"""

import asyncio
import json
import logging
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from navaja_api.config import Config, leer_config
from navaja_api.seguridad import aislamiento
from navaja_api.seguridad.aislamiento import (
    ABI_RED,
    AislamientoNoDisponible,
    descendientes,
    llamadas_prohibidas,
    matar_descendientes,
    programa_seccomp,
    version_landlock,
)
from navaja_api.trabajos import gestor as modulo_gestor
from navaja_api.trabajos.cola import ColaEnMemoria
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.gestor import GestorTrabajos

solo_linux = pytest.mark.skipif(sys.platform != "linux", reason="El aislamiento solo va en Linux")
ABI = version_landlock()
con_landlock = pytest.mark.skipif(ABI < 1, reason="El kernel no tiene Landlock")
con_red = pytest.mark.skipif(ABI < ABI_RED, reason="Landlock sin restricción de red (ABI < 4)")
con_senales = pytest.mark.skipif(ABI < 6, reason="Landlock sin restricción de señales (ABI < 6)")
con_seccomp = pytest.mark.skipif(
    programa_seccomp(aislamiento.maquina()) is None, reason="Arquitectura sin filtro de seccomp"
)
EPERM = 1


# --- Proceso de un trabajo ----------------------------------------------------------------------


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
import json, os
resultados = {}
def probar(nombre, accion):
    try:
        accion()
        resultados[nombre] = "permitido"
    except PermissionError:
        resultados[nombre] = "denegado"
    except OSError as error:
        resultados[nombre] = f"error-{error.errno}"
"""
_GUARDAR = "\nopen('resultados.json', 'w').write(json.dumps(resultados))\n"


def _resultados(carpeta: Path) -> dict[str, str]:
    return json.loads((carpeta / "resultados.json").read_text())


def _vivo(pid: int) -> bool:
    """Si el proceso existe y no es un zombi."""
    try:
        datos = Path(f"/proc/{pid}/stat").read_bytes()
    except OSError:
        return False
    return datos[datos.rfind(b")") + 2 :].split()[0] != b"Z"


def _esperar_archivo(ruta: Path, segundos: float = 20) -> None:
    limite = time.monotonic() + segundos
    while not ruta.exists():
        assert time.monotonic() < limite, "El archivo no aparece"
        time.sleep(0.05)


@solo_linux
@con_landlock
def test_el_trabajo_solo_lee_y_escribe_en_su_carpeta(tmp_path: Path) -> None:
    otro = tmp_path / "otro-trabajo"
    otro.mkdir()
    (otro / "entrada.pdf").write_text("SECRETO")
    codigo = (
        _PROBAR
        + f"probar('leer-otro', lambda: open({str(otro / 'entrada.pdf')!r}).read())\n"
        + f"probar('listar-base', lambda: os.listdir({str(tmp_path)!r}))\n"
        + f"probar('escribir-fuera', lambda: open({str(tmp_path / 'fuera.txt')!r}, 'w'))\n"
        + "probar('escribir-tmp', lambda: open(f'/tmp/navaja-{os.getpid()}', 'w'))\n"
        + "probar('leer-proc', lambda: open('/proc/1/cmdline').read())\n"
        + "probar('escribir-dentro', lambda: open('dentro.txt', 'w').write('x'))\n"
        + "probar('leer-dentro', lambda: open('dentro.txt').read())\n"
        + "probar('leer-sistema', lambda: open('/etc/ld.so.cache', 'rb').read(1))\n"
        + "probar('dev-null', lambda: open(os.devnull, 'w').write('x'))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    resultados = _resultados(carpeta)
    assert resultados["leer-otro"] == "denegado"
    assert resultados["listar-base"] == "denegado"
    assert resultados["escribir-fuera"] == "denegado"
    assert resultados["escribir-tmp"] == "denegado"
    assert resultados["leer-proc"] == "denegado"
    assert resultados["escribir-dentro"] == "permitido"
    assert resultados["leer-dentro"] == "permitido"
    assert resultados["leer-sistema"] in ("permitido", "error-2")
    assert resultados["dev-null"] == "permitido"
    assert not (tmp_path / "fuera.txt").exists()


@solo_linux
@con_landlock
def test_los_programas_que_lanza_heredan_el_encierro(tmp_path: Path) -> None:
    otro = tmp_path / "otro-trabajo"
    otro.mkdir()
    (otro / "entrada.pdf").write_text("SECRETO")
    nieto = (
        "import sys\n"
        "try:\n"
        f"    open({str(otro / 'entrada.pdf')!r}).read()\n"
        "    print('permitido')\n"
        "except PermissionError:\n"
        "    print('denegado')\n"
    )
    codigo = (
        "import subprocess, sys\n"
        f"salida = subprocess.run([sys.executable, '-c', {nieto!r}], capture_output=True,"
        " text=True, check=True).stdout\n"
        "open('nieto.txt', 'w').write(salida.strip())\n"
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert (carpeta / "nieto.txt").read_text() == "denegado"


@solo_linux
@con_red
def test_el_trabajo_no_se_conecta_ni_escucha_por_tcp(tmp_path: Path) -> None:
    with socket.socket() as servidor:
        servidor.bind(("127.0.0.1", 0))
        servidor.listen()
        servidor.settimeout(0.2)
        puerto = servidor.getsockname()[1]
        codigo = (
            "import socket\n"
            + _PROBAR
            + "probar('conectar', lambda: socket.create_connection("
            + f"('127.0.0.1', {puerto}), timeout=3).close())\n"
            + "probar('escuchar', lambda: socket.socket().bind(('127.0.0.1', 0)))\n"
            + _GUARDAR
        )
        carpeta = tmp_path / "trabajo"
        _ejecutar(carpeta, codigo)
        with pytest.raises(TimeoutError):
            servidor.accept()
    resultados = _resultados(carpeta)
    assert resultados == {"conectar": "denegado", "escuchar": "denegado"}


@solo_linux
@con_senales
def test_con_abi_6_el_trabajo_no_manda_senales_fuera(tmp_path: Path) -> None:
    # SIGWINCH: si llegara, el proceso de las pruebas la ignoraría.
    codigo = (
        "import signal\n"
        + _PROBAR
        + f"probar('senal', lambda: os.kill({os.getpid()}, signal.SIGWINCH))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert _resultados(carpeta) == {"senal": "denegado"}


# Un nieto que intenta salir de su grupo con setsid() y, si sigue vivo a los 4 s, lo apunta.
_NIETO_QUE_ESCAPA = (
    "import os, time\n"
    "try:\n"
    "    os.setsid()\n"
    "    estado = 'permitido'\n"
    "except OSError as error:\n"
    "    estado = f'error-{error.errno}'\n"
    "open('nieto-setsid.txt', 'w').write(estado)\n"
    "time.sleep(4)\n"
    "open('nieto-sigue-vivo.txt', 'w').write('x')\n"
)


@solo_linux
@pytest.mark.parametrize("final", ["responde", "se-pasa-de-tiempo"])
def test_un_nieto_con_setsid_no_sobrevive_al_trabajo(tmp_path: Path, final: str) -> None:
    codigo = (
        "import os, subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', {_NIETO_QUE_ESCAPA!r}])\n"
        "for _ in range(200):\n"
        "    if os.path.exists('nieto-setsid.txt'):\n"
        "        break\n"
        "    time.sleep(0.05)\n"
    )
    if final == "se-pasa-de-tiempo":
        codigo += "time.sleep(60)\n"
    carpeta = tmp_path / "trabajo"
    trabajo = _ejecutar(carpeta, codigo, tiempo=20 if final == "responde" else 3)
    if final == "se-pasa-de-tiempo":
        assert trabajo.codigo == "tiempo-agotado"
    assert (carpeta / "nieto-setsid.txt").exists()
    time.sleep(5)
    assert not (carpeta / "nieto-sigue-vivo.txt").exists()


@solo_linux
@con_seccomp
def test_setsid_y_setpgid_fallan_en_lo_que_lanza_el_trabajo(tmp_path: Path) -> None:
    # En un programa lanzado por el trabajo, que no lidera ni su grupo ni su sesión: sin el
    # filtro, las dos llamadas funcionarían. (En el propio proceso del trabajo, que ya hizo
    # `setsid()`, fallarían de todos modos.)
    nieto = (
        _PROBAR
        + "probar('setpgid', lambda: os.setpgid(0, 0))\n"
        + "probar('setsid', os.setsid)\n"
        + "probar('getpid', os.getpid)\n"
        + _GUARDAR
    )
    codigo = (
        f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {nieto!r}], check=True)\n"
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert _resultados(carpeta) == {
        "setpgid": "denegado",
        "setsid": "denegado",
        "getpid": "permitido",
    }


@solo_linux
@con_seccomp
def test_el_trabajo_no_puede_vigilar_la_carpeta_de_trabajos(tmp_path: Path) -> None:
    # Con inotify sobre la carpeta base vería crearse las carpetas de los demás trabajos, que
    # se llaman como su id (la llave de su resultado).
    codigo = (
        "import ctypes\n"
        + _PROBAR
        + "libc = ctypes.CDLL(None, use_errno=True)\n"
        + "def comprobar(valor):\n"
        + "    if valor == -1:\n"
        + "        numero = ctypes.get_errno()\n"
        + "        raise OSError(numero, os.strerror(numero))\n"
        + "    return valor\n"
        + "def vigilar():\n"
        + "    try:\n"
        + "        fd = comprobar(libc.inotify_init1(0))\n"
        + "    except OSError:\n"
        + "        fd = os.open('.', os.O_RDONLY)\n"
        + f"    comprobar(libc.inotify_add_watch(fd, {str(tmp_path).encode()!r}, 0x100))\n"
        + "probar('inotify-init', lambda: comprobar(libc.inotify_init1(0)))\n"
        + "probar('inotify-add-watch', vigilar)\n"
        + "probar('fanotify-init', lambda: comprobar(libc.fanotify_init(0, 0)))\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert _resultados(carpeta) == {
        "inotify-init": "denegado",
        "inotify-add-watch": "denegado",
        "fanotify-init": "denegado",
    }


@solo_linux
@con_seccomp
def test_el_trabajo_no_puede_crear_sockets(tmp_path: Path) -> None:
    # Landlock solo limita TCP: UDP y los sockets UNIX con ruta los cierra seccomp.
    codigo = (
        "import socket\n"
        + _PROBAR
        + "probar('udp', lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))\n"
        + "probar('tcp6', lambda: socket.socket(socket.AF_INET6, socket.SOCK_STREAM))\n"
        + "probar('unix', lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))\n"
        + "probar('par', lambda: socket.socketpair())\n"
        + _GUARDAR
    )
    carpeta = tmp_path / "trabajo"
    _ejecutar(carpeta, codigo)
    assert set(_resultados(carpeta).values()) == {"denegado"}


@solo_linux
def test_matar_descendientes_alcanza_a_un_nieto_con_setsid(tmp_path: Path) -> None:
    """Sin seccomp: el nieto sale de su grupo y `killpg` no lo vería, pero cuelga del hijo."""
    marca = tmp_path / "nieto.pid"
    nieto = (
        "import os, sys, time\n"
        "os.setsid()\n"
        "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
        "time.sleep(60)\n"
    )
    hijo = (
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', {nieto!r}, {str(marca)!r}])\n"
        "time.sleep(60)\n"
    )
    proceso = subprocess.Popen([sys.executable, "-c", hijo])
    try:
        _esperar_archivo(marca)
        pid_nieto = int(marca.read_text())
        assert pid_nieto in descendientes(proceso.pid)
        matar_descendientes(proceso.pid)
        limite = time.monotonic() + 10
        while _vivo(pid_nieto):
            assert time.monotonic() < limite, "El nieto sigue vivo"
            time.sleep(0.05)
        assert descendientes(proceso.pid) == set()
    finally:
        proceso.kill()
        proceso.wait(timeout=10)


@solo_linux
def test_el_proceso_del_trabajo_cierra_los_descriptores_heredados() -> None:
    # En un proceso aparte: cerrar descriptores en el de las pruebas lo rompería.
    codigo = (
        "import os, sys\n"
        "from navaja_api.trabajos.proceso import cerrar_descriptores_heredados\n"
        "heredado = os.open(os.devnull, os.O_RDONLY)\n"
        "lejano = os.dup2(heredado, 900)\n"
        "lector, respuesta = os.pipe()\n"
        "cerrar_descriptores_heredados(respuesta)\n"
        "abiertos = []\n"
        "for fd in (heredado, lejano, lector, respuesta, 0, 1, 2):\n"
        "    try:\n"
        "        os.fstat(fd)\n"
        "        abiertos.append(fd)\n"
        "    except OSError:\n"
        "        pass\n"
        "print(abiertos == [respuesta, 0, 1, 2])\n"
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=30
    )
    assert salida.stdout.strip() == "True"


def test_cerrar_descriptores_nunca_pide_un_rango_vacio(monkeypatch: pytest.MonkeyPatch) -> None:
    """En Linux, `os.closerange(0, 0)` acaba en `close_range(0, -1)`, que lo cierra todo (también
    la tubería de respuesta). Corre en cualquier sistema: `os.closerange` es de mentira."""
    from multiprocessing import resource_tracker

    from navaja_api.trabajos.proceso import cerrar_descriptores_heredados

    rangos: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(os, "sysconf", lambda _nombre: 64, raising=False)
    monkeypatch.setattr(os, "closerange", lambda bajo, alto: rangos.append((bajo, alto)))
    for flujo in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(sys, flujo, None)
    # Lo restaura monkeypatch: la función lo pone a None.
    monkeypatch.setattr(resource_tracker._resource_tracker, "_fd", None, raising=False)

    cerrar_descriptores_heredados(7)

    assert all(bajo < alto for bajo, alto in rangos)
    cerrados = {fd for bajo, alto in rangos for fd in range(bajo, alto)}
    assert cerrados == set(range(64)) - {0, 1, 2, 7}


@solo_linux
def test_descendientes_de_un_proceso_sin_hijos_esta_vacio() -> None:
    proceso = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert descendientes(proceso.pid) == set()
        assert proceso.pid in descendientes(os.getpid())
    finally:
        proceso.kill()
        proceso.wait(timeout=10)


@pytest.mark.skipif(sys.platform == "linux", reason="Fuera de Linux no hace nada")
def test_fuera_de_linux_no_hay_landlock_ni_descendientes() -> None:
    assert version_landlock() == 0
    assert descendientes(os.getpid()) == set()
    aislamiento.aislar_proceso(str(Path.cwd()), exigir_landlock=True)


def test_con_otro_hilo_vivo_no_aisla(monkeypatch: pytest.MonkeyPatch) -> None:
    # Landlock y seccomp solo encierran al hilo que los llama: con otro hilo vivo, falla antes
    # de tocar nada (ni siquiera `prctl`, que fuera de Linux no existe).
    monkeypatch.setattr(aislamiento.sys, "platform", "linux")
    monkeypatch.setattr(aislamiento, "version_landlock", lambda: 8)
    monkeypatch.setattr(aislamiento, "hay_filtro_seccomp", lambda: True)
    parar = threading.Event()
    otro = threading.Thread(target=parar.wait)
    otro.start()
    try:
        with pytest.raises(RuntimeError, match="un solo hilo"):
            aislamiento.aislar_proceso(str(Path.cwd()), exigir_landlock=True)
    finally:
        parar.set()
        otro.join()


def _sin_tocar_el_proceso(monkeypatch: pytest.MonkeyPatch, abi: int, *, seccomp: bool) -> list:
    """`aislar_proceso` ve Linux, la ABI `abi` y (o no) filtro de seccomp; lo que aplicaría se
    apunta en la lista que devuelve en vez de hacerse."""
    aplicado: list = []
    monkeypatch.setattr(aislamiento, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(aislamiento, "version_landlock", lambda: abi)
    monkeypatch.setattr(aislamiento, "hay_filtro_seccomp", lambda: seccomp)
    monkeypatch.setattr(aislamiento, "os", SimpleNamespace(listdir=lambda _: ["1"]))
    monkeypatch.setattr(aislamiento, "_prctl", lambda *a: aplicado.append(("prctl", *a)))
    monkeypatch.setattr(aislamiento, "aplicar_landlock", lambda *a: aplicado.append("landlock"))
    monkeypatch.setattr(aislamiento, "aplicar_seccomp", lambda: aplicado.append("seccomp"))
    return aplicado


@pytest.mark.parametrize("abi", [0, 1, 4, 5])
def test_exigiendo_landlock_con_abi_menor_que_6_el_trabajo_falla_sin_aplicar_nada(
    abi: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Segunda barrera: el servidor ya no arranca así, pero el trabajo tampoco se fía.
    aplicado = _sin_tocar_el_proceso(monkeypatch, abi, seccomp=True)
    with pytest.raises(OSError, match="Landlock"):
        aislamiento.aislar_proceso("carpeta", exigir_landlock=True)
    assert aplicado == []


def test_exigiendo_landlock_sin_filtro_de_seccomp_el_trabajo_falla_sin_aplicar_nada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    aplicado = _sin_tocar_el_proceso(monkeypatch, 8, seccomp=False)
    with pytest.raises(OSError, match="seccomp"):
        aislamiento.aislar_proceso("carpeta", exigir_landlock=True)
    assert aplicado == []


@pytest.mark.parametrize("abi", [6, 8])
def test_exigiendo_landlock_con_abi_6_o_mayor_lo_aplica_todo(
    abi: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    aplicado = _sin_tocar_el_proceso(monkeypatch, abi, seccomp=True)
    aislamiento.aislar_proceso("carpeta", exigir_landlock=True)
    assert "landlock" in aplicado
    assert aplicado[-1] == "seccomp"


@pytest.mark.parametrize(("abi", "con_landlock"), [(0, False), (5, True)])
def test_sin_exigir_landlock_aplica_lo_que_haya(
    abi: int, con_landlock: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Solo con NAVAJA_PERMITIR_SIN_LANDLOCK=1: el servidor ya avisó de lo que falta.
    aplicado = _sin_tocar_el_proceso(monkeypatch, abi, seccomp=False)
    aislamiento.aislar_proceso("carpeta", exigir_landlock=False)
    assert ("landlock" in aplicado) is con_landlock
    assert aplicado[-1] == "seccomp"


@solo_linux
def test_con_un_hilo_que_python_no_ve_no_aisla() -> None:
    # Un hilo de `_thread` no cuenta en `threading.active_count()`, como uno que arranque una
    # biblioteca nativa: se ve en /proc/self/task. En otro proceso, para no aislar las pruebas.
    codigo = (
        "import _thread, threading\n"
        "from navaja_api.seguridad import aislamiento\n"
        "cerrojo = _thread.allocate_lock()\n"
        "cerrojo.acquire()\n"
        "_thread.start_new_thread(cerrojo.acquire, ())\n"
        "assert threading.active_count() == 1\n"
        "try:\n"
        "    aislamiento.aislar_proceso('.', exigir_landlock=False)\n"
        "except RuntimeError as error:\n"
        "    print(error)\n"
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=60
    )
    assert "un solo hilo" in salida.stdout


# --- Filtro de seccomp, sin kernel: se interpreta aquí ------------------------------------------

AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
SETSID = {"x86_64": 112, "aarch64": 157}
SETPGID = {"x86_64": 109, "aarch64": 154}
# Comprobados con las tablas del kernel (syscall_64.tbl y asm-generic/unistd.h).
PROHIBIDAS = {
    "x86_64": {
        "setsid": 112,
        "setpgid": 109,
        "inotify_init": 253,
        "inotify_init1": 294,
        "inotify_add_watch": 254,
        "fanotify_init": 300,
        "fanotify_mark": 301,
        "socket": 41,
        "socketpair": 53,
        "io_uring_setup": 425,
    },
    "aarch64": {
        "setsid": 157,
        "setpgid": 154,
        "inotify_init1": 26,
        "inotify_add_watch": 27,
        "fanotify_init": 262,
        "fanotify_mark": 263,
        "socket": 198,
        "socketpair": 199,
        "io_uring_setup": 425,
    },
}
PERMITIR = 0x7FFF0000
RECHAZAR = 0x00050000 | EPERM


def _interpretar(programa: list[bytes], numero: int, arquitectura: int) -> int:
    """BPF clásico, solo con las instrucciones que usa el filtro."""
    datos = struct.pack("=iI", numero, arquitectura) + bytes(56)
    acumulador = 0
    pc = 0
    while True:
        codigo, si, no, valor = struct.unpack("=HBBI", programa[pc])
        if codigo == 0x20:  # LD W ABS
            acumulador = struct.unpack_from("=I", datos, valor)[0]
            pc += 1
        elif codigo == 0x15:  # JEQ K
            pc += 1 + (si if acumulador == valor else no)
        elif codigo == 0x35:  # JGE K
            pc += 1 + (si if acumulador >= valor else no)
        elif codigo == 0x06:  # RET K
            return valor
        else:
            raise AssertionError(f"Instrucción inesperada {codigo:#x}")


@pytest.mark.parametrize("arquitectura", ["x86_64", "aarch64"])
def test_el_filtro_rechaza_setsid_y_setpgid_y_deja_lo_demas(arquitectura: str) -> None:
    programa = programa_seccomp(arquitectura)
    assert programa is not None
    propia = AUDIT_ARCH[arquitectura]
    assert _interpretar(programa, SETSID[arquitectura], propia) == RECHAZAR
    assert _interpretar(programa, SETPGID[arquitectura], propia) == RECHAZAR
    for numero in (0, 1, 39, 57, 59, 61, 63, 220, 221, 435, 444):
        if numero not in (SETSID[arquitectura], SETPGID[arquitectura]):
            assert _interpretar(programa, numero, propia) == PERMITIR, numero
    # Otra arquitectura (p. ej. llamadas de 32 bits): todo rechazado.
    assert _interpretar(programa, 39, 0x40000003) == RECHAZAR


@pytest.mark.parametrize("arquitectura", ["x86_64", "aarch64"])
def test_el_filtro_rechaza_inotify_fanotify_sockets_e_io_uring(arquitectura: str) -> None:
    assert llamadas_prohibidas(arquitectura) == PROHIBIDAS[arquitectura]
    programa = programa_seccomp(arquitectura)
    assert programa is not None
    propia = AUDIT_ARCH[arquitectura]
    for nombre, numero in PROHIBIDAS[arquitectura].items():
        assert _interpretar(programa, numero, propia) == RECHAZAR, nombre
    # Las vecinas siguen permitidas: inotify_rm_watch, accept, connect, io_uring_enter...
    vecinas = {"x86_64": (255, 42, 43, 426), "aarch64": (28, 200, 203, 426)}[arquitectura]
    for numero in vecinas:
        assert _interpretar(programa, numero, propia) == PERMITIR, numero


def test_el_filtro_rechaza_las_llamadas_x32() -> None:
    programa = programa_seccomp("x86_64")
    assert programa is not None
    assert _interpretar(programa, 0x40000000 | 112, AUDIT_ARCH["x86_64"]) == RECHAZAR
    assert _interpretar(programa, 0x40000000 | 39, AUDIT_ARCH["x86_64"]) == RECHAZAR


def test_sin_numeros_conocidos_no_hay_filtro() -> None:
    assert programa_seccomp("riscv64") is None
    assert llamadas_prohibidas("riscv64") is None


# --- Arranque de la API sin Landlock o con una ABI anterior a la 6 ------------------------------


_MENSAJE_ABI_ANTIGUA = (
    "El Landlock del kernel es anterior a la ABI 6 y los trabajos podrían mandar señales al "
    "servidor. Para arrancar igualmente: NAVAJA_PERMITIR_SIN_LANDLOCK=1."
)


def _gestor(tmp_path: Path, permitir: bool) -> GestorTrabajos:
    return GestorTrabajos(
        Config(carpeta_trabajos=tmp_path / "base", permitir_sin_landlock=permitir)
    )


def test_sin_landlock_la_api_no_arranca(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 0)
    with pytest.raises(AislamientoNoDisponible):
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()


def test_sin_landlock_y_con_permiso_arranca_y_lo_avisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 0)
    with caplog.at_level(logging.WARNING, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=True).comprobar_aislamiento()
    assert "Sin Landlock" in caplog.text


@pytest.mark.parametrize("abi", [1, 3, 4, 5])
def test_con_landlock_anterior_a_la_abi_6_la_api_no_arranca(
    abi: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Con ABI < 6 un trabajo podría mandar señales al servidor (mismo usuario).
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: abi)
    with (
        caplog.at_level(logging.INFO, logger="navaja.trabajos"),
        pytest.raises(AislamientoNoDisponible, match="NAVAJA_PERMITIR_SIN_LANDLOCK") as error,
    ):
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()
    # Mensaje fijo, igual para cualquier ABI: la del kernel solo va en la línea de siempre.
    assert str(error.value) == _MENSAJE_ABI_ANTIGUA
    assert str(tmp_path) not in str(error.value)
    assert f"Landlock: ABI {abi}." in caplog.messages
    assert str(tmp_path) not in caplog.text


def test_con_landlock_sin_red_y_con_permiso_arranca_y_lo_avisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 3)
    with caplog.at_level(logging.WARNING, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=True).comprobar_aislamiento()
    assert "sin red" in caplog.text
    assert "sin señales" in caplog.text


@pytest.mark.parametrize("abi", [4, 5])
def test_con_landlock_sin_senales_y_con_permiso_arranca_y_lo_avisa(
    abi: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: abi)
    with caplog.at_level(logging.WARNING, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=True).comprobar_aislamiento()
    assert "sin señales" in caplog.text
    assert "sin red" not in caplog.text


@pytest.mark.parametrize("abi", [6, 8])
@pytest.mark.parametrize("permitir", [False, True])
def test_con_landlock_abi_6_o_mayor_arranca_sin_avisar(
    abi: int,
    permitir: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: abi)
    monkeypatch.setattr(modulo_gestor, "hay_filtro_seccomp", lambda: True)
    with caplog.at_level(logging.WARNING, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=permitir).comprobar_aislamiento()
    assert caplog.text == ""


def test_al_arrancar_registra_la_version_de_landlock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 6)
    with caplog.at_level(logging.INFO, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()
    assert "Landlock: ABI 6." in caplog.messages
    # Ni la carpeta ni ninguna otra ruta.
    assert str(tmp_path) not in caplog.text


def test_sin_filtro_de_seccomp_la_api_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 6)
    monkeypatch.setattr(aislamiento, "maquina", lambda: "riscv64")
    with pytest.raises(AislamientoNoDisponible, match="NAVAJA_PERMITIR_SIN_LANDLOCK") as error:
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()
    assert str(error.value) == (
        "No hay filtro de seccomp para esta arquitectura y los trabajos podrían abrir sockets. "
        "Para arrancar igualmente: NAVAJA_PERMITIR_SIN_LANDLOCK=1."
    )
    assert "riscv64" not in str(error.value)
    assert str(tmp_path) not in str(error.value)


def test_sin_filtro_de_seccomp_y_con_permiso_arranca_y_lo_avisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 6)
    monkeypatch.setattr(aislamiento, "maquina", lambda: "riscv64")
    with caplog.at_level(logging.WARNING, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=True).comprobar_aislamiento()
    assert "Sin filtro de seccomp" in caplog.text


@pytest.mark.parametrize("dentro", ["igual", "debajo"])
def test_con_la_carpeta_al_alcance_de_los_trabajos_no_arranca(
    dentro: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Si la carpeta de trabajos cuelga de una ruta de lectura, cada trabajo leería las demás.
    lectura = tmp_path / "usr"
    lectura.mkdir()
    base = lectura if dentro == "igual" else lectura / "trabajos"
    monkeypatch.setattr(modulo_gestor.sys, "platform", "linux")
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: 6)
    monkeypatch.setattr(aislamiento, "rutas_de_lectura", lambda: [str(lectura)])
    gestor = GestorTrabajos(Config(carpeta_trabajos=base))
    with pytest.raises(AislamientoNoDisponible, match="carpeta de trabajos") as error:
        gestor.comprobar_aislamiento()
    assert str(tmp_path) not in str(error.value)


def test_una_carpeta_vecina_de_una_ruta_de_lectura_no_esta_a_su_alcance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "usr").mkdir()
    monkeypatch.setattr(aislamiento, "rutas_de_lectura", lambda: [str(tmp_path / "usr")])
    assert not aislamiento.carpeta_al_alcance_de_los_trabajos(tmp_path / "usr-trabajos")
    assert aislamiento.carpeta_al_alcance_de_los_trabajos(tmp_path / "usr" / "x")


@pytest.mark.parametrize(("valor", "esperado"), [("", False), ("0", False), ("1", True)])
def test_la_variable_para_arrancar_sin_landlock(valor: str, esperado: bool, tmp_path: Path) -> None:
    entorno = {"NAVAJA_CARPETA_TRABAJOS": str(tmp_path), "NAVAJA_PERMITIR_SIN_LANDLOCK": valor}
    assert leer_config(entorno).permitir_sin_landlock is esperado


@pytest.mark.parametrize("valor", ["true", "si", "sí", "2", "yes"])
def test_otro_valor_de_la_variable_no_arranca(valor: str, tmp_path: Path) -> None:
    entorno = {"NAVAJA_CARPETA_TRABAJOS": str(tmp_path), "NAVAJA_PERMITIR_SIN_LANDLOCK": valor}
    with pytest.raises(ValueError, match="NAVAJA_PERMITIR_SIN_LANDLOCK") as error:
        leer_config(entorno)
    assert valor not in str(error.value).replace("NAVAJA_PERMITIR_SIN_LANDLOCK", "")


def test_por_defecto_no_se_permite_arrancar_sin_landlock(tmp_path: Path) -> None:
    assert leer_config({"NAVAJA_CARPETA_TRABAJOS": str(tmp_path)}).permitir_sin_landlock is False
    assert Config(carpeta_trabajos=tmp_path).permitir_sin_landlock is False
