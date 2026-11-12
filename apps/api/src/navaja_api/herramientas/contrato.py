"""Contrato común de las herramientas que se ejecutan en el servidor."""

import dataclasses
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from navaja_api.herramientas.tipos import (
    MENSAJES,
    CodigoError,
    Donde,
    Entrada,
    ErrorHerramienta,
    Ficha,
    Limites,
)
from navaja_api.seguridad.validacion import validar_entrada

__all__ = [
    "MENSAJES",
    "TIPOS_MIME_PERMITIDOS",
    "CodigoError",
    "Donde",
    "Entrada",
    "ErrorHerramienta",
    "Ficha",
    "Herramienta",
    "Limites",
    "Resultado",
    "ejecutar_herramienta",
]

# Lista cerrada: cada tipo nuevo se añade a propósito junto con la herramienta que lo produce.
TIPOS_MIME_PERMITIDOS = frozenset({"application/pdf", "text/markdown", "application/zip"})

# Nombre de descarga fijo en kebab-case con extensión: nunca deriva del nombre original.
_NOMBRE_SUGERIDO = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\.[a-z0-9]+")


@dataclass(frozen=True)
class Resultado:
    ruta: Path
    """Archivo de salida. Tras `ejecutar_herramienta` es absoluta y está dentro de la carpeta."""
    tipo_mime: str
    nombre_sugerido: str


class Herramienta[Opciones: BaseModel](Protocol):
    ficha: Ficha
    tipo_opciones: type[Opciones]

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: Opciones
    ) -> Resultado:
        """Procesa los archivos y escribe la salida solo dentro de `carpeta_trabajo`."""
        ...


def _comprobar_resultado(resultado: object, carpeta: Path) -> Resultado:
    """Devuelve el resultado con la ruta resuelta o lanza `ErrorHerramienta("desconocido")`."""
    if not isinstance(resultado, Resultado):
        raise ErrorHerramienta("desconocido")
    if resultado.tipo_mime not in TIPOS_MIME_PERMITIDOS:
        raise ErrorHerramienta("desconocido")
    if not isinstance(resultado.nombre_sugerido, str) or not _NOMBRE_SUGERIDO.fullmatch(
        resultado.nombre_sugerido
    ):
        raise ErrorHerramienta("desconocido")
    # Una ruta relativa dependería del directorio actual del proceso.
    if not isinstance(resultado.ruta, Path) or not resultado.ruta.is_absolute():
        raise ErrorHerramienta("desconocido")
    # resolve() sigue enlaces simbólicos y quita los «..»: se compara el destino real.
    ruta = resultado.ruta.resolve()
    if not (ruta.is_relative_to(carpeta) and ruta.is_file()):
        raise ErrorHerramienta("desconocido")
    return dataclasses.replace(resultado, ruta=ruta)


def ejecutar_herramienta[Opciones: BaseModel](
    herramienta: Herramienta[Opciones],
    archivos: list[Path],
    carpeta_trabajo: Path,
    opciones: Opciones,
) -> Resultado:
    """Único punto de entrada: valida, ejecuta y comprueba el resultado."""
    carpeta = carpeta_trabajo.resolve()
    codigo: CodigoError | None = None
    try:
        validar_entrada(herramienta.ficha, archivos)
        resultado = _comprobar_resultado(herramienta.ejecutar(archivos, carpeta, opciones), carpeta)
    except ErrorHerramienta as error:
        codigo = error.codigo
    except Exception:
        codigo = "desconocido"
    if codigo is not None:
        # Se lanza fuera del except para no arrastrar __cause__ ni __context__: la excepción
        # original (o la causa de un ErrorHerramienta de la herramienta) puede llevar rutas.
        raise ErrorHerramienta(codigo)
    return resultado
