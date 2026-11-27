"""Validación común de los archivos de entrada."""

import stat
from pathlib import Path

from navaja_api.herramientas.tipos import ErrorHerramienta, Ficha

CABECERA_PDF = b"%PDF-"


def validar_entrada(ficha: Ficha, archivos: list[Path]) -> None:
    """Lanza `ErrorHerramienta` si la entrada no cumple las reglas comunes.

    Se mira el contenido, nunca la extensión ni el tipo MIME: los decide quien sube el archivo.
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
    # El recuento de páginas llega con pikepdf en la tarea 11.
