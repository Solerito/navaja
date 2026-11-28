"""Validación común de los archivos de entrada.

Se abre cada PDF con pikepdf (qpdf) dentro del proceso aislado del trabajo, nunca en el proceso
principal de la API: `validar_entrada` solo se llama desde `ejecutar_herramienta`. pikepdf se
importa aquí, al cargar el módulo, para que sus bibliotecas estén cargadas antes de que el
proceso del trabajo se aísle (y en todo caso viven dentro del entorno de Python, que Landlock
deja leer).
"""

import contextlib
import logging
import stat
import warnings
from collections.abc import Iterator
from pathlib import Path

import pikepdf

from navaja_api.herramientas.tipos import CodigoError, ErrorHerramienta, Ficha

CABECERA_PDF = b"%PDF-"

# qpdf manda sus mensajes al registro `pikepdf._core`, y llevan la ruta del archivo y trozos
# del contenido. Se cortan para todo el proceso: ni se escriben ni llegan al registro raíz
# (sin manejador, Python los escribiría igualmente en stderr).
_registro_pikepdf = logging.getLogger("pikepdf")
_registro_pikepdf.setLevel(logging.CRITICAL + 1)
_registro_pikepdf.propagate = False
_registro_pikepdf.addHandler(logging.NullHandler())


@contextlib.contextmanager
def abrir_pdf(ruta: Path) -> Iterator[pikepdf.Pdf]:
    """Abre `ruta` con pikepdf, sin avisos por `warnings` ni por stderr, y lo cierra al salir.

    qpdf repara lo que puede: un PDF que abre con avisos vale. Las excepciones de pikepdf
    salen tal cual y su mensaje lleva la ruta: quien llama las convierte en un código, sin
    registrarlas ni encadenarlas.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pikepdf.open(ruta, suppress_warnings=True) as pdf:
            yield pdf


def _paginas(archivo: Path) -> int:
    """Páginas de `archivo`, o `ErrorHerramienta` si está cifrado o no se puede leer."""
    codigo: CodigoError | None = None
    paginas = 0
    try:
        with abrir_pdf(archivo) as pdf:
            # Cualquier cifrado, también solo con contraseña de propietario (restricciones):
            # reescribir el PDF las quitaría.
            if pdf.is_encrypted:
                codigo = "pdf-protegido"
            else:
                # Recorre el árbol de páginas: si está roto, falla aquí.
                paginas = len(pdf.pages)
    except pikepdf.PasswordError:
        codigo = "pdf-protegido"
    except MemoryError:
        codigo = "desconocido"
    except Exception:
        # Dañado, o no es un PDF aunque empiece por `%PDF-`.
        codigo = "pdf-danado"
    if codigo is not None:
        # Fuera del except: el mensaje de pikepdf lleva la ruta y no debe ir encadenado.
        raise ErrorHerramienta(codigo)
    return paginas


def validar_entrada(ficha: Ficha, archivos: list[Path]) -> None:
    """Lanza `ErrorHerramienta` si la entrada no cumple las reglas comunes.

    Se mira el contenido, nunca la extensión ni el tipo MIME: los decide quien sube el archivo.
    Las páginas se suman entre todos los archivos, como en la web.
    """
    if len(archivos) < ficha.entrada.minimo_archivos:
        raise ErrorHerramienta("sin-archivos")
    if len(archivos) > ficha.entrada.maximo_archivos:
        raise ErrorHerramienta("demasiados-archivos")
    for archivo in archivos:
        estado = archivo.stat()
        # Antes que el tamaño: en Linux una carpeta «pesa» 4096 bytes y daría `demasiado-grande`.
        if not stat.S_ISREG(estado.st_mode):
            raise ErrorHerramienta("desconocido")
        if estado.st_size > ficha.limites.tamano_maximo_bytes:
            raise ErrorHerramienta("demasiado-grande")
        with archivo.open("rb") as entrada:
            # La cabecera se exige en el byte 0, más estricto que algunos lectores; es intencionado.
            if entrada.read(len(CABECERA_PDF)) != CABECERA_PDF:
                raise ErrorHerramienta("no-es-pdf")
    total = 0
    for archivo in archivos:
        total += _paginas(archivo)
        if total > ficha.limites.paginas_maximas:
            raise ErrorHerramienta("demasiadas-paginas")
    if total == 0:
        raise ErrorHerramienta("sin-paginas")
