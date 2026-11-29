"""Borrado de las carpetas de los trabajos."""

import contextlib
import os
import re
import secrets
import shutil
import stat
from pathlib import Path

# `secrets.token_urlsafe(32)`: 32 bytes al azar (256 bits) en 43 caracteres.
PATRON_ID = re.compile(r"[A-Za-z0-9_-]{43}")


def nuevo_id() -> str:
    """Identificador imposible de adivinar; también es el nombre de la carpeta del trabajo."""
    return secrets.token_urlsafe(32)


def es_id(texto: str) -> bool:
    return PATRON_ID.fullmatch(texto) is not None


def borrar_carpeta(carpeta: Path) -> None:
    """Borra la carpeta de un trabajo. Si algo queda (un archivo abierto en Windows), la
    limpieza periódica lo vuelve a intentar."""
    if carpeta.is_symlink():
        with contextlib.suppress(OSError):
            carpeta.unlink()
        return
    shutil.rmtree(carpeta, ignore_errors=True)


def carpetas_de_trabajos(base: Path) -> list[Path]:
    """Entradas de `base` con nombre de trabajo.

    Solo esas: si `NAVAJA_CARPETA_TRABAJOS` apuntara por error a otra carpeta, no se borraría
    nada que no hubiera creado el servidor.
    """
    try:
        return [entrada for entrada in base.iterdir() if es_id(entrada.name)]
    except OSError:
        return []


class CarpetaInsegura(RuntimeError):
    """La carpeta de trabajos no es una carpeta propia y cerrada: el servidor no arranca."""


def comprobar_carpeta_trabajos(base: Path) -> None:
    """En POSIX, exige que `base` sea una carpeta de verdad (no un enlace), del usuario que
    arranca el servidor y con permisos 0700. Si no, lanza `CarpetaInsegura`.

    Fuera del contenedor, la carpeta por defecto está en el temporal del sistema, con un nombre
    predecible: otro usuario del equipo podría haberla creado antes (para leer los trabajos) o
    dejar un enlace a otra carpeta (que el arranque vaciaría). En Windows no se comprueba.
    """
    if os.name != "posix":
        return
    datos = os.lstat(base)
    if not stat.S_ISDIR(datos.st_mode):
        raise CarpetaInsegura(
            f"La carpeta de trabajos {base} no es una carpeta (¿un enlace o un archivo?). "
            "Bórrala o elige otra con NAVAJA_CARPETA_TRABAJOS."
        )
    if datos.st_uid != os.geteuid():
        raise CarpetaInsegura(
            f"La carpeta de trabajos {base} es de otro usuario. "
            "Bórrala o elige otra con NAVAJA_CARPETA_TRABAJOS."
        )
    if stat.S_IMODE(datos.st_mode) != 0o700:
        raise CarpetaInsegura(
            f"La carpeta de trabajos {base} debe tener permisos 0700 "
            f"y tiene {stat.S_IMODE(datos.st_mode):04o}. Corrígelos con `chmod 700`."
        )


def vaciar_carpeta_trabajos(base: Path) -> None:
    """Borra todas las carpetas de trabajos de `base` (al arrancar y al apagar)."""
    for carpeta in carpetas_de_trabajos(base):
        if carpeta.is_dir() and not carpeta.is_symlink():
            borrar_carpeta(carpeta)
        else:
            with contextlib.suppress(OSError):
                carpeta.unlink()
