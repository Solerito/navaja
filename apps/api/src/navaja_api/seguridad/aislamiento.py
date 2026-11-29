"""Aislamiento del proceso de cada trabajo frente a los demás trabajos y al servidor (solo Linux).

Todos los trabajos corren con el mismo usuario que el servidor. Un PDF que explotara un fallo
de Ghostscript podría leer las carpetas de otros trabajos, conectarse a la API o dejar procesos
vivos. Por eso, en el proceso de cada trabajo y en todo lo que lance:

- **Landlock**: solo puede leer y escribir en la carpeta de su trabajo y leer (y ejecutar) las
  rutas del sistema que necesitan Python y los programas de las herramientas. Con ABI 4 o
  superior, tampoco puede conectarse ni escuchar por TCP; con ABI 6, ni mandar señales ni
  conectarse a sockets abstractos fuera de su trabajo.
- **seccomp**: ni `setsid` ni `setpgid`, para que todo lo que lance se quede en su grupo de
  procesos y `killpg` lo alcance aunque el propio proceso del trabajo haya muerto antes. Ni
  `inotify` ni `fanotify`, con los que podría vigilar la carpeta de trabajos y conocer los id
  (la llave de cada resultado) de los demás. Ni `socket` ni `socketpair`, porque Landlock solo
  limita TCP y quedarían UDP y los sockets UNIX con ruta; ni `io_uring_setup`, que permitiría
  crear sockets sin pasar por `socket`. Ni Python ni Ghostscript necesitan nada de eso en un
  trabajo.
- **`PR_SET_CHILD_SUBREAPER`**: los descendientes huérfanos quedan colgando del proceso del
  trabajo, y el servidor los busca y los mata antes de matarlo a él (`matar_descendientes`).

Todo con `ctypes` y las llamadas al sistema, sin dependencias. Fuera de Linux no hace nada.
"""

import contextlib
import ctypes
import os
import platform
import signal
import stat
import struct
import sys
import threading
from pathlib import Path

import navaja_api

# Llamadas al sistema de Landlock: mismo número en todas las arquitecturas.
_SYS_LANDLOCK_CREATE_RULESET = 444
_SYS_LANDLOCK_ADD_RULE = 445
_SYS_LANDLOCK_RESTRICT_SELF = 446
_LANDLOCK_CREATE_RULESET_VERSION = 1
_LANDLOCK_RULE_PATH_BENEATH = 1

# Derechos sobre archivos (`linux/landlock.h`). Los de ABI 1 son los 13 primeros bits.
_FS_EXECUTE = 1 << 0
_FS_WRITE_FILE = 1 << 1
_FS_READ_FILE = 1 << 2
_FS_READ_DIR = 1 << 3
_FS_MAKE_CHAR = 1 << 6
_FS_MAKE_BLOCK = 1 << 11
_FS_ABI_1 = (1 << 13) - 1
_FS_REFER = 1 << 13  # ABI 2
_FS_TRUNCATE = 1 << 14  # ABI 3
_FS_IOCTL_DEV = 1 << 15  # ABI 5
# Los únicos que se pueden dar sobre un archivo (no una carpeta).
_FS_DE_ARCHIVO = _FS_EXECUTE | _FS_WRITE_FILE | _FS_READ_FILE | _FS_TRUNCATE | _FS_IOCTL_DEV

_NET_BIND_TCP = 1 << 0  # ABI 4
_NET_CONNECT_TCP = 1 << 1
_SCOPE_ABSTRACT_UNIX_SOCKET = 1 << 0  # ABI 6
_SCOPE_SIGNAL = 1 << 1

# Con ABI 4 se puede cerrar la red TCP; con ABI 6 (kernel 6.12), las señales y los sockets
# abstractos fuera del trabajo. Con una ABI menor que 6 la API no arranca, salvo con
# `NAVAJA_PERMITIR_SIN_LANDLOCK=1` (`GestorTrabajos.comprobar_aislamiento`).
ABI_RED = 4
ABI_ALCANCE = 6

_PR_SET_SECCOMP = 22
_PR_SET_CHILD_SUBREAPER = 36
_PR_SET_NO_NEW_PRIVS = 38
_SECCOMP_MODE_FILTER = 2

# Rutas del sistema que el trabajo puede leer y ejecutar, además del Python que lo ejecuta y
# del propio paquete. Las que no existan se saltan. Nada de /proc: desde ahí se verían las
# órdenes de los procesos de otros trabajos, con la ruta (y el id) de su carpeta.
_RUTAS_DE_SISTEMA = (
    # Programas y bibliotecas (también Ghostscript, sus recursos y las fuentes de /usr/share).
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    # Cargador de bibliotecas, fuentes y configuración de Ghostscript.
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d",
    "/etc/fonts",
    "/etc/ghostscript",
    "/etc/localtime",
    "/var/lib/ghostscript",
    "/var/cache/fontconfig",
    "/dev/urandom",
)
# Dispositivos que también se escriben: `subprocess.DEVNULL` abre /dev/null para escribir.
_DISPOSITIVOS_DE_ESCRITURA = ("/dev/null",)


class AislamientoNoDisponible(RuntimeError):
    """Los trabajos no se aislarían bien (el kernel no tiene Landlock o su ABI es menor que
    `ABI_ALCANCE`, y no se ha permitido arrancar así, o la carpeta de trabajos está al alcance
    de los trabajos): la API no arranca."""


def _libc() -> ctypes.CDLL:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def _fallo() -> OSError:
    numero = ctypes.get_errno()
    return OSError(numero, os.strerror(numero))


def _prctl(opcion: int, valor: object = 0) -> None:
    """`prctl(opcion, valor, 0, 0, 0)`; `valor` es un entero o un puntero de ctypes."""
    argumento = ctypes.c_ulong(valor) if isinstance(valor, int) else valor
    cero = ctypes.c_ulong(0)
    if _libc().prctl(ctypes.c_int(opcion), argumento, cero, cero, cero):
        raise _fallo()


def version_landlock() -> int:
    """La versión (ABI) de Landlock del kernel, o 0 si no lo tiene o no es Linux."""
    if sys.platform != "linux":
        return 0
    try:
        version = _libc().syscall(
            ctypes.c_long(_SYS_LANDLOCK_CREATE_RULESET),
            ctypes.c_void_p(None),
            ctypes.c_long(0),
            ctypes.c_long(_LANDLOCK_CREATE_RULESET_VERSION),
        )
    except (OSError, AttributeError):
        return 0
    return max(int(version), 0)


def _derechos_de_archivos(abi: int) -> int:
    derechos = _FS_ABI_1
    if abi >= 2:
        derechos |= _FS_REFER
    if abi >= 3:
        derechos |= _FS_TRUNCATE
    if abi >= 5:
        derechos |= _FS_IOCTL_DEV
    return derechos


def rutas_de_lectura() -> list[str]:
    """Lo que el trabajo puede leer y ejecutar: Python, el paquete y las rutas del sistema."""
    propias = {
        sys.prefix,
        sys.base_prefix,
        sys.exec_prefix,
        sys.base_exec_prefix,
        os.path.dirname(os.path.realpath(sys.executable)),
        str(Path(navaja_api.__file__).resolve().parent),
    }
    return sorted(propias) + list(_RUTAS_DE_SISTEMA)


def _anadir_regla(
    libc: ctypes.CDLL, conjunto: int, ruta: str, derechos: int, *, exigida: bool
) -> None:
    """Da `derechos` sobre `ruta` (y lo que cuelga de ella). Si es un archivo, solo los que
    admite un archivo. Una ruta que no existe se salta, salvo que sea `exigida`."""
    try:
        descriptor = os.open(ruta, os.O_PATH | os.O_CLOEXEC)
    except OSError:
        if exigida:
            raise
        return
    try:
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            derechos &= _FS_DE_ARCHIVO
        # struct landlock_path_beneath_attr: __u64 y __s32, empaquetado (12 bytes).
        atributos = ctypes.create_string_buffer(struct.pack("=Qi", derechos, descriptor))
        if (
            libc.syscall(
                ctypes.c_long(_SYS_LANDLOCK_ADD_RULE),
                ctypes.c_long(conjunto),
                ctypes.c_long(_LANDLOCK_RULE_PATH_BENEATH),
                atributos,
                ctypes.c_long(0),
            )
            != 0
        ):
            raise _fallo()
    finally:
        os.close(descriptor)


def aplicar_landlock(abi: int, carpeta: str) -> None:
    """Encierra este proceso, y lo que lance después, en `carpeta`. Lanza `OSError` si falla.

    Necesita `PR_SET_NO_NEW_PRIVS`, que se pone aquí.
    """
    libc = _libc()
    archivos = _derechos_de_archivos(abi)
    red = _NET_BIND_TCP | _NET_CONNECT_TCP if abi >= ABI_RED else 0
    alcance = _SCOPE_ABSTRACT_UNIX_SOCKET | _SCOPE_SIGNAL if abi >= ABI_ALCANCE else 0
    # struct landlock_ruleset_attr: cada versión añade un __u64; se pasa el tamaño que conoce.
    tamano = 8 if abi < ABI_RED else 16 if abi < ABI_ALCANCE else 24
    atributos = ctypes.create_string_buffer(struct.pack("=QQQ", archivos, red, alcance)[:tamano])
    conjunto = libc.syscall(
        ctypes.c_long(_SYS_LANDLOCK_CREATE_RULESET),
        atributos,
        ctypes.c_long(tamano),
        ctypes.c_long(0),
    )
    if conjunto < 0:
        raise _fallo()
    try:
        # Su carpeta: todo menos ejecutar lo que haya escrito y crear dispositivos.
        _anadir_regla(
            libc,
            conjunto,
            carpeta,
            archivos & ~(_FS_EXECUTE | _FS_MAKE_CHAR | _FS_MAKE_BLOCK),
            exigida=True,
        )
        for ruta in rutas_de_lectura():
            _anadir_regla(
                libc, conjunto, ruta, _FS_EXECUTE | _FS_READ_FILE | _FS_READ_DIR, exigida=False
            )
        for ruta in _DISPOSITIVOS_DE_ESCRITURA:
            _anadir_regla(
                libc,
                conjunto,
                ruta,
                archivos & (_FS_READ_FILE | _FS_WRITE_FILE | _FS_TRUNCATE | _FS_IOCTL_DEV),
                exigida=False,
            )
        _prctl(_PR_SET_NO_NEW_PRIVS, 1)
        if libc.syscall(
            ctypes.c_long(_SYS_LANDLOCK_RESTRICT_SELF), ctypes.c_long(conjunto), ctypes.c_long(0)
        ):
            raise _fallo()
    finally:
        os.close(conjunto)


# seccomp: el filtro es un programa de BPF clásico sobre `struct seccomp_data`, que lleva el
# número de la llamada en el byte 0 y la arquitectura en el 4.
_BPF_LD_W_ABS = 0x20
_BPF_JEQ_K = 0x15
_BPF_JGE_K = 0x35
_BPF_RET_K = 0x06
_SECCOMP_RET_ALLOW = 0x7FFF0000
_SECCOMP_RET_ERRNO_EPERM = 0x00050000 | 1
# Arquitectura (AUDIT_ARCH_*) y números de las llamadas prohibidas en cada una, comprobados con
# las tablas del kernel (`arch/x86/entry/syscalls/syscall_64.tbl` y
# `include/uapi/asm-generic/unistd.h`, la de aarch64, que no tiene `inotify_init`).
_LLAMADAS_PROHIBIDAS: dict[str, tuple[int, dict[str, int]]] = {
    "x86_64": (
        0xC000003E,
        {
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
    ),
    "aarch64": (
        0xC00000B7,
        {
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
    ),
}
# En x86_64, las llamadas de x32 llevan este bit: se rechazan todas.
_X32 = 0x40000000


class _ProgramaBpf(ctypes.Structure):
    _fields_ = (("longitud", ctypes.c_ushort), ("instrucciones", ctypes.c_void_p))


def _instruccion(codigo: int, si: int, no: int, valor: int) -> bytes:
    # struct sock_filter: __u16 code, __u8 jt, __u8 jf, __u32 k.
    return struct.pack("=HBBI", codigo, si, no, valor)


def maquina() -> str:
    """La arquitectura con el nombre que usa el kernel (`x86_64`, `aarch64`...)."""
    nombre = platform.machine().lower()
    return {"amd64": "x86_64", "x86-64": "x86_64", "arm64": "aarch64"}.get(nombre, nombre)


def llamadas_prohibidas(arquitectura_de: str) -> dict[str, int] | None:
    """Nombre → número de las llamadas que rechaza el filtro, o `None` si no se conocen."""
    if arquitectura_de not in _LLAMADAS_PROHIBIDAS:
        return None
    return dict(_LLAMADAS_PROHIBIDAS[arquitectura_de][1])


def programa_seccomp(arquitectura_de: str) -> list[bytes] | None:
    """Las instrucciones del filtro que rechaza las llamadas de `_LLAMADAS_PROHIBIDAS` (y, en
    x86_64, todo x32), o `None` si no se conocen sus números en esa arquitectura. Una llamada
    con otra arquitectura (p. ej. de 32 bits) también se rechaza."""
    if arquitectura_de not in _LLAMADAS_PROHIBIDAS:
        return None
    arquitectura, prohibidas = _LLAMADAS_PROHIBIDAS[arquitectura_de]
    comprobaciones = [(_BPF_JGE_K, _X32)] if arquitectura_de == "x86_64" else []
    comprobaciones += [(_BPF_JEQ_K, numero) for numero in prohibidas.values()]
    # 0: arquitectura; 1: ¿la esperada? 2: si no, se rechaza; 3: número de la llamada;
    # después, cada comprobación salta a «rechazar» (la última); si ninguna, se permite.
    rechazar = 4 + len(comprobaciones) + 1
    programa = [
        _instruccion(_BPF_LD_W_ABS, 0, 0, 4),
        _instruccion(_BPF_JEQ_K, 1, 0, arquitectura),
        _instruccion(_BPF_RET_K, 0, 0, _SECCOMP_RET_ERRNO_EPERM),
        _instruccion(_BPF_LD_W_ABS, 0, 0, 0),
    ]
    for codigo, valor in comprobaciones:
        programa.append(_instruccion(codigo, rechazar - (len(programa) + 1), 0, valor))
    programa.append(_instruccion(_BPF_RET_K, 0, 0, _SECCOMP_RET_ALLOW))
    programa.append(_instruccion(_BPF_RET_K, 0, 0, _SECCOMP_RET_ERRNO_EPERM))
    return programa


def hay_filtro_seccomp() -> bool:
    """Si en esta arquitectura se conoce el filtro de seccomp (x86_64 y aarch64)."""
    return programa_seccomp(maquina()) is not None


def aplicar_seccomp() -> bool:
    """Filtro de seccomp que hace fallar (con EPERM) las llamadas de `_LLAMADAS_PROHIBIDAS` en
    este proceso y en todo lo que lance. Devuelve si se ha puesto: en una arquitectura sin
    números conocidos, no (entonces el servidor no arranca, salvo con
    `NAVAJA_PERMITIR_SIN_LANDLOCK=1`, y lo avisa).

    Pone `PR_SET_NO_NEW_PRIVS`, que necesita. Lanza `OSError` si el kernel lo rechaza.
    """
    programa = programa_seccomp(maquina())
    if programa is None:
        return False
    instrucciones = ctypes.create_string_buffer(b"".join(programa))
    descripcion = _ProgramaBpf(len(programa), ctypes.cast(instrucciones, ctypes.c_void_p))
    _prctl(_PR_SET_NO_NEW_PRIVS, 1)
    # prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &programa, 0, 0).
    cero = ctypes.c_ulong(0)
    if _libc().prctl(
        ctypes.c_int(_PR_SET_SECCOMP),
        ctypes.c_ulong(_SECCOMP_MODE_FILTER),
        ctypes.byref(descripcion),
        cero,
        cero,
    ):
        raise _fallo()
    return True


def aislar_proceso(carpeta: str, *, exigir_landlock: bool) -> None:
    """Todo el aislamiento, en el proceso del trabajo. Lanza `OSError` si algo falla, y el
    trabajo falla: mejor que correr sin aislar.

    Con `exigir_landlock`, falla antes de aplicar nada si el kernel no tiene Landlock, si su ABI
    es menor que `ABI_ALCANCE` o si no hay filtro de seccomp para esta arquitectura: es la
    misma exigencia que el servidor comprueba al arrancar, repetida en cada trabajo. Sin
    `exigir_landlock` (solo con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`), aplica lo que haya (el
    servidor ya avisó de lo que falta al arrancar).

    Landlock y seccomp solo se aplican al hilo que los llama (y a lo que lance después): con
    otro hilo vivo, ese seguiría sin encierro. Por eso, si hay más de uno, falla. Se miran los
    hilos de Python y también los del sistema (`/proc/self/task`, antes de que Landlock deje de
    dejar leer `/proc`): una biblioteca nativa puede arrancar hilos que Python no ve.
    """
    if sys.platform != "linux":
        return
    abi = version_landlock()
    if exigir_landlock:
        if abi < 1:
            raise OSError("Landlock no está disponible.")
        if abi < ABI_ALCANCE:
            raise OSError("Landlock es anterior a la ABI 6.")
        if not hay_filtro_seccomp():
            raise OSError("No hay filtro de seccomp para esta arquitectura.")
    if threading.active_count() != 1 or len(os.listdir("/proc/self/task")) != 1:
        raise RuntimeError("El aislamiento necesita que el proceso tenga un solo hilo.")
    _prctl(_PR_SET_CHILD_SUBREAPER, 1)
    _prctl(_PR_SET_NO_NEW_PRIVS, 1)
    if abi >= 1:
        aplicar_landlock(abi, carpeta)
    aplicar_seccomp()


def carpeta_al_alcance_de_los_trabajos(carpeta: Path) -> bool:
    """Si `carpeta` (la de todos los trabajos) cae dentro de alguna ruta que cualquier trabajo
    puede leer: entonces cada uno podría leer las carpetas de los demás."""
    real = Path(os.path.realpath(carpeta))
    for ruta in rutas_de_lectura():
        lectura = Path(os.path.realpath(ruta))
        if real == lectura or lectura in real.parents:
            return True
    return False


def _padres() -> dict[int, int]:
    """pid → pid del padre de cada proceso vivo, sin los zombis (ya están muertos)."""
    padres: dict[int, int] = {}
    try:
        entradas = os.listdir("/proc")
    except OSError:
        return padres
    for nombre in entradas:
        if not nombre.isdigit():
            continue
        try:
            with open(f"/proc/{nombre}/stat", "rb") as archivo:
                datos = archivo.read()
        except OSError:
            continue
        # «pid (nombre) estado ppid ...»: el nombre puede llevar espacios y paréntesis.
        campos = datos[datos.rfind(b")") + 2 :].split()
        if len(campos) < 2 or campos[0] == b"Z":
            continue
        with contextlib.suppress(ValueError):
            padres[int(nombre)] = int(campos[1])
    return padres


def descendientes(pid: int) -> set[int]:
    """Los procesos vivos que cuelgan de `pid` (hijos, nietos...). Vacío fuera de Linux."""
    if sys.platform != "linux":
        return set()
    hijos: dict[int, list[int]] = {}
    for proceso, padre in _padres().items():
        hijos.setdefault(padre, []).append(proceso)
    encontrados: set[int] = set()
    pendientes = [pid]
    while pendientes:
        for hijo in hijos.get(pendientes.pop(), ()):
            if hijo not in encontrados:
                encontrados.add(hijo)
                pendientes.append(hijo)
    return encontrados


def matar_descendientes(pid: int, rondas: int = 50) -> None:
    """Mata con SIGKILL a todos los descendientes de `pid`, también los que hayan hecho
    `setsid()`. Solo sirve mientras `pid` vive: es su subreaper y los huérfanos cuelgan de él.

    Se repite hasta que no queda ninguno, por si alguno lanza otro mientras se recorre /proc.
    """
    for _ in range(rondas):
        vivos = descendientes(pid)
        if not vivos:
            return
        for proceso in vivos:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(proceso, signal.SIGKILL)
