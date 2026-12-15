"""Lo que corre dentro del proceso aparte de cada trabajo.

El proceso hijo devuelve el resultado como JSON por una tubería y nunca con pickle: procesa
archivos de desconocidos y el proceso principal no debe deserializar objetos que vengan de él.
"""

import contextlib
import json
import math
import os
import sys
import tempfile
import time
import warnings
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path

from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, ejecutar_herramienta
from navaja_api.herramientas.plazo import fijar_plazo
from navaja_api.herramientas.registro import HERRAMIENTAS
from navaja_api.seguridad.aislamiento import aislar_proceso
from navaja_api.seguridad.proceso import impedir_volcados

# Ningún archivo que escriba un trabajo puede pasar de aquí (solo Linux).
ARCHIVO_MAXIMO_BYTES = 100 * 1024 * 1024
# Margen del tope de CPU sobre el tiempo máximo: es un respaldo, el que manda es el reloj.
MARGEN_CPU_S = 5
# Tras responder, el proceso espera a que el servidor lo mate (con todos sus descendientes,
# que cuelgan de él mientras vive). Si nadie lo hace en este tiempo, sale solo.
ESPERA_TRAS_RESPONDER_S = 30

# Lo único que se conserva del entorno del servidor. SYSTEMROOT solo existe en Windows, donde
# Python y los programas que lance lo necesitan para arrancar.
_ENTORNO_CONSERVADO = ("PATH", "LANG", "SYSTEMROOT")
_ENTORNO_EN_LA_CARPETA = ("TMPDIR", "TEMP", "TMP", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME")


@dataclass(frozen=True)
class LimitesProceso:
    memoria_bytes: int
    cpu_s: int
    archivo_bytes: int = ARCHIVO_MAXIMO_BYTES
    exigir_landlock: bool = True
    """Sin Landlock en el kernel, con una ABI menor que 6 o sin filtro de seccomp para la
    arquitectura, el trabajo falla antes de aplicar nada (`aislar_proceso`): el servidor ya lo
    comprueba al arrancar y esto es una segunda barrera. Solo es `False` con
    `NAVAJA_PERMITIR_SIN_LANDLOCK=1` (ver `docs/arquitectura.md`)."""
    tiempo_maximo_s: float | None = None
    """El del trabajo (el de la ficha de su herramienta o, si no lo pone, el del servidor): las
    herramientas lo leen con `tiempo_restante` para poner a sus programas un tope por debajo."""

    @classmethod
    def para(
        cls, memoria_bytes: int, tiempo_maximo_s: float, *, exigir_landlock: bool = True
    ) -> "LimitesProceso":
        return cls(
            memoria_bytes=memoria_bytes,
            cpu_s=math.ceil(tiempo_maximo_s) + MARGEN_CPU_S,
            exigir_landlock=exigir_landlock,
            tiempo_maximo_s=tiempo_maximo_s,
        )


def cerrar_descriptores_heredados(conservar: int) -> None:
    """Cierra todo descriptor salvo 0, 1, 2 (y los de `sys.std*`) y `conservar`, la tubería
    de respuesta. Solo en POSIX, y antes de abrir nada más.

    Con el contexto `spawn`, el proceso hereda el extremo de escritura de la tubería del
    resource tracker de multiprocessing, que corre sin encierro: con él, un trabajo podría
    hacer que el tracker escribiera lo que quisiera en la salida de errores del servidor o
    borrara memoria compartida del mismo usuario. Se olvida también en el propio módulo: si
    algo lo necesitara después, arrancaría otro tracker, ya dentro del encierro.

    También cierra el extremo de escritura del `sentinel` de multiprocessing: por eso el padre
    no espera a `proceso.sentinel` en POSIX, sino a `sentinela_del_proceso` (`cola.py`).
    """
    if os.name != "posix":
        return
    quedan = {0, 1, 2, conservar}
    for flujo in (sys.stdin, sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            quedan.add(flujo.fileno())  # type: ignore[union-attr]
    try:
        maximo = os.sysconf("SC_OPEN_MAX")
    except (OSError, ValueError):
        maximo = 65536
    # Nunca un rango vacío: en Linux, `os.closerange(a, a)` llama a `close_range(a, a - 1)` y,
    # con `a = 0`, el -1 se lee sin signo y cierra todos los descriptores, también la tubería.
    siguiente = 0
    for descriptor in sorted(quedan):
        if siguiente < descriptor:
            os.closerange(siguiente, descriptor)
        siguiente = descriptor + 1
    if siguiente < maximo:
        os.closerange(siguiente, maximo)
    from multiprocessing import resource_tracker

    with contextlib.suppress(AttributeError):
        resource_tracker._resource_tracker._fd = None  # type: ignore[attr-defined]


def silenciar_salida() -> None:
    """Manda a /dev/null la salida del proceso y la de los programas que lance.

    Una traza o un aviso podrían llevar rutas o trozos del contenido.
    """
    nulo = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(nulo, 1)
        os.dup2(nulo, 2)
    finally:
        os.close(nulo)
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    warnings.simplefilter("ignore")


def aplicar_limites(limites: LimitesProceso) -> None:
    """Memoria, tamaño de archivo y CPU del proceso, y preferencia para el OOM killer.

    Solo en Linux. Si no se puede poner un límite, el trabajo falla: mejor que correr sin él.
    """
    if sys.platform != "linux":
        return
    import resource

    for recurso, blando, duro in (
        (resource.RLIMIT_AS, limites.memoria_bytes, limites.memoria_bytes),
        (resource.RLIMIT_FSIZE, limites.archivo_bytes, limites.archivo_bytes),
        # Al blando llega SIGXCPU; al duro, SIGKILL.
        (resource.RLIMIT_CPU, limites.cpu_s, limites.cpu_s + MARGEN_CPU_S),
    ):
        _, duro_actual = resource.getrlimit(recurso)
        if duro_actual != resource.RLIM_INFINITY:
            duro = min(duro, duro_actual)
        resource.setrlimit(recurso, (min(blando, duro), duro))
    # Si falta memoria en el contenedor, que caiga antes un trabajo que el servidor.
    with contextlib.suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")


def aislar_entorno(carpeta: str) -> None:
    """Entorno mínimo: todo temporal, caché o configuración del proceso, y de los programas que
    lance, queda en `carpeta`. Nada del entorno del servidor pasa salvo lo imprescindible."""
    conservado = {
        nombre: os.environ[nombre] for nombre in _ENTORNO_CONSERVADO if nombre in os.environ
    }
    os.environ.clear()
    os.environ.update(conservado)
    for nombre in _ENTORNO_EN_LA_CARPETA:
        os.environ[nombre] = carpeta
    tempfile.tempdir = carpeta
    # Una herramienta que escriba con una ruta relativa también escribe dentro.
    os.chdir(carpeta)


def _mensaje(salida: object) -> dict[str, str | None]:
    if not isinstance(salida, Resultado):
        return {"codigo": "desconocido"}
    return {
        "ruta": str(salida.ruta),
        "tipo_mime": str(salida.tipo_mime),
        "nombre_sugerido": str(salida.nombre_sugerido),
        "aviso": None if salida.aviso is None else str(salida.aviso),
    }


def proceso_hijo(
    emisor: Connection,
    carpeta: str,
    funcion: object,
    argumentos: tuple[object, ...],
    limites: LimitesProceso | None = None,
) -> None:
    """Punto de entrada del proceso: ejecuta `funcion` y manda el resultado o el código.

    Después espera a que el servidor lo mate: mientras vive, los programas que haya lanzado
    (también los que se hayan escapado de su grupo) cuelgan de él y el servidor los encuentra.
    """
    mensaje: dict[str, str | None]
    try:
        # Lo primero, antes de abrir nada: luego un número cerrado podría reutilizarse.
        cerrar_descriptores_heredados(emisor.fileno())
        if limites is not None and limites.tiempo_maximo_s is not None:
            fijar_plazo(limites.tiempo_maximo_s)
        silenciar_salida()
        if hasattr(os, "setsid"):
            # Grupo de procesos propio: al matarlo caen también los programas que lance.
            os.setsid()
        if limites is not None:
            aplicar_limites(limites)
        # Después de los límites: sin volcados, /proc/self pasa a ser de root y ya no se podría
        # escribir `oom_score_adj`. Así otro trabajo, con el mismo usuario, no puede leer su
        # memoria con `ptrace` ni por /proc/<pid>/mem. Se pierde en los programas que lance
        # (`execve` lo restablece). Si no se puede, el trabajo falla, como con los límites.
        if sys.platform == "linux" and not impedir_volcados():
            raise OSError
        aislar_entorno(carpeta)
        # Lo último antes de la herramienta: Landlock, seccomp y subreaper (solo Linux).
        aislar_proceso(
            carpeta, exigir_landlock=limites.exigir_landlock if limites is not None else True
        )
        salida = funcion(*argumentos)  # type: ignore[operator]
    except ErrorHerramienta as error:
        mensaje = {"codigo": error.codigo}
    except BaseException:
        # Sin traza: podría llevar rutas o fragmentos del contenido.
        mensaje = {"codigo": "desconocido"}
    else:
        mensaje = _mensaje(salida)
    try:
        emisor.send_bytes(json.dumps(mensaje).encode("utf-8"))
    finally:
        emisor.close()
    time.sleep(ESPERA_TRAS_RESPONDER_S)


def ejecutar_trabajo(
    id_herramienta: str,
    entradas: tuple[str, ...],
    carpeta: str,
    opciones: dict[str, object],
) -> Resultado:
    """El trabajo de verdad: busca la herramienta y la ejecuta con `ejecutar_herramienta`.

    Se busca en todo el registro: la ruta ya comprobó que estaba publicada, y aquí el entorno
    del servidor (con `NAVAJA_HERRAMIENTA_EJEMPLO`) ya no está.
    """
    herramienta = HERRAMIENTAS.get(id_herramienta)
    if herramienta is None:
        raise ErrorHerramienta("desconocido")
    return ejecutar_herramienta(herramienta, [Path(e) for e in entradas], Path(carpeta), opciones)
