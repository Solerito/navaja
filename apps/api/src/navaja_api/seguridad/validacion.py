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

    Sin `inherit_page_attributes`: con él, pikepdf recorre el árbol de páginas entero al abrir
    (y hace una copia por cada página repetida) antes de que se pueda mirar el límite.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pikepdf.open(ruta, suppress_warnings=True, inherit_page_attributes=False) as pdf:
            yield pdf


def _objeto(objeto: object) -> tuple[int, int] | None:
    """El número y la generación de un objeto indirecto; `None` si es directo (o un escalar,
    que pikepdf ya da como valor de Python)."""
    if isinstance(objeto, pikepdf.Object) and objeto.is_indirect:
        return objeto.objgen
    return None


def _es_intermedio(nodo: object) -> bool:
    """Como qpdf: un diccionario con `/Kids` (de cualquier tipo y no nulo) es un nodo
    intermedio; cualquier otro diccionario, una página. Los flujos no son diccionarios."""
    return isinstance(nodo, pikepdf.Dictionary) and nodo.get("/Kids") is not None


def _paginas_del_arbol(pdf: pikepdf.Pdf, tope: int) -> int | None:
    """Las páginas del árbol, contadas como las cuenta qpdf, o `None` en cuanto pasan de `tope`.

    `len(pdf.pages)` hace una copia de la página por cada referencia repetida en `/Kids`: un
    `/Kids` de 6 MB con un millón de `3 0 R` son unos 2 GB de memoria antes de poder mirar el
    límite. Por eso, antes, se recorre aquí el árbol, sin recursión y con tope, con las reglas de
    qpdf (`getAllPages`): se sube por `/Parent` desde la raíz, las entradas que no son
    diccionarios se ignoran y un nodo intermedio (o su `/Kids`) que aparece dos veces es un
    bucle. De cada `/Kids` se miran como mucho las entradas que quedan para el tope y una más:
    si tiene más, ya no caben y no se recorre.

    Lanza `ValueError` donde qpdf fallaría: una raíz sin `/Kids` o un bucle.
    """
    nodo = pdf.Root.get("/Pages")
    subidos: set[tuple[int, int]] = set()
    while isinstance(nodo, pikepdf.Dictionary) and nodo.get("/Parent") is not None:
        clave = _objeto(nodo)
        if clave is not None:
            if clave in subidos:
                break  # Como qpdf: el bucle se ve después, al bajar.
            subidos.add(clave)
        nodo = nodo.get("/Parent")
    if not _es_intermedio(nodo):
        raise ValueError("La raíz del árbol de páginas no tiene /Kids.")
    vistos: set[tuple[int, int]] = set()

    def visitar(objeto: object) -> None:
        clave = _objeto(objeto)
        if clave is not None:
            if clave in vistos:
                raise ValueError("Bucle en el árbol de páginas.")
            vistos.add(clave)

    visitar(nodo)
    paginas = 0
    pendientes: list[pikepdf.Dictionary] = [nodo]
    while pendientes:
        hijos = pendientes.pop().get("/Kids")
        visitar(hijos)
        if not isinstance(hijos, pikepdf.Array):
            continue  # qpdf lo trata como un /Kids vacío.
        quedan = tope - paginas
        for indice in range(min(len(hijos), quedan + 1)):
            hijo = hijos[indice]
            if _es_intermedio(hijo):
                visitar(hijo)
                pendientes.append(hijo)
            elif isinstance(hijo, pikepdf.Dictionary):
                paginas += 1
                if paginas > tope:
                    return None
        if len(hijos) > quedan:
            return None
    return paginas


def _paginas(archivo: Path, tope: int) -> int:
    """Páginas de `archivo`, o `ErrorHerramienta` si está cifrado, no se puede leer o tiene
    más de `tope`."""
    codigo: CodigoError | None = None
    paginas = 0
    try:
        with abrir_pdf(archivo) as pdf:
            # Cualquier cifrado, también solo con contraseña de propietario (restricciones):
            # reescribir el PDF las quitaría.
            if pdf.is_encrypted:
                codigo = "pdf-protegido"
            elif _paginas_del_arbol(pdf, tope) is None:
                codigo = "demasiadas-paginas"
            else:
                # La cifra de qpdf; si el árbol está roto de otra forma, falla aquí.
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
    Las páginas se suman entre todos los archivos.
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
        total += _paginas(archivo, ficha.limites.paginas_maximas - total)
        if total > ficha.limites.paginas_maximas:
            raise ErrorHerramienta("demasiadas-paginas")
    if total == 0:
        raise ErrorHerramienta("sin-paginas")
