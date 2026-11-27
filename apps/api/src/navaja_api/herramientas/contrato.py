"""Contrato común de las herramientas que se ejecutan en el servidor."""

import dataclasses
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, get_args

from pydantic import BaseModel, ValidationError

from navaja_api.herramientas.tipos import (
    MENSAJES,
    Aviso,
    CodigoError,
    Donde,
    Entrada,
    ErrorHerramienta,
    Ficha,
    Limites,
)
from navaja_api.seguridad.validacion import validar_entrada

__all__ = [
    "AVISOS",
    "MENSAJES",
    "TIPOS_MIME_PERMITIDOS",
    "Aviso",
    "CodigoError",
    "Donde",
    "Entrada",
    "ErrorHerramienta",
    "Ficha",
    "Herramienta",
    "Limites",
    "Resultado",
    "comprobar_resultado",
    "ejecutar_herramienta",
]

# Lista cerrada: cada tipo nuevo se añade a propósito junto con la herramienta que lo produce.
TIPOS_MIME_PERMITIDOS = frozenset({"application/pdf", "text/markdown", "application/zip"})
AVISOS: frozenset[str] = frozenset(get_args(Aviso))

# Nombre de descarga fijo en kebab-case con extensión: nunca deriva del nombre original.
_NOMBRE_SUGERIDO = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\.[a-z0-9]+")


@dataclass(frozen=True)
class Resultado:
    ruta: Path
    """Archivo de salida. Tras `ejecutar_herramienta` es absoluta y está dentro de la carpeta."""
    tipo_mime: str
    nombre_sugerido: str
    aviso: Aviso | None = None
    """Lo que la web debe explicar junto al resultado; `None` si no hay nada que decir."""


class Herramienta[Opciones: BaseModel](Protocol):
    ficha: Ficha
    tipo_opciones: type[Opciones]
    programas: tuple[str, ...]
    """Programas externos que lanza (p. ej. `gs`). Sin ellos, las pruebas que la ejecutan se
    saltan fuera de la CI y fallan dentro."""

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: Opciones
    ) -> Resultado:
        """Procesa los archivos y escribe la salida solo dentro de `carpeta_trabajo`."""
        ...


def comprobar_resultado(resultado: object, carpeta: Path) -> Resultado:
    """Devuelve el resultado con la ruta resuelta o lanza `ErrorHerramienta("desconocido")`.

    `carpeta` debe estar ya resuelta. La cola la vuelve a usar con lo que devuelve el proceso
    del trabajo: no se fía de él.
    """
    if not isinstance(resultado, Resultado):
        raise ErrorHerramienta("desconocido")
    if resultado.aviso is not None and not (
        isinstance(resultado.aviso, str) and resultado.aviso in AVISOS
    ):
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


def _validar_opciones[Opciones: BaseModel](
    herramienta: Herramienta[Opciones], opciones: Opciones | Mapping[str, object]
) -> Opciones:
    """Opciones ya construidas o un `dict` (lo que llega de la API) que se valida aquí."""
    if isinstance(opciones, herramienta.tipo_opciones):
        return opciones
    if isinstance(opciones, Mapping):
        try:
            return herramienta.tipo_opciones.model_validate(dict(opciones))
        except ValidationError:
            # El ValidationError lleva los valores recibidos: ni se registra ni se encadena.
            pass
    raise ErrorHerramienta("opciones-no-validas")


def ejecutar_herramienta[Opciones: BaseModel](
    herramienta: Herramienta[Opciones],
    archivos: list[Path],
    carpeta_trabajo: Path,
    opciones: Opciones | Mapping[str, object],
) -> Resultado:
    """Único punto de entrada: valida, ejecuta y comprueba el resultado.

    `opciones` puede ser un `dict`: se valida con `tipo_opciones` de la herramienta y, si no
    vale, falla con `opciones-no-validas`.
    """
    carpeta = carpeta_trabajo.resolve()
    codigo: CodigoError | None = None
    try:
        validar_entrada(herramienta.ficha, archivos)
        validadas = _validar_opciones(herramienta, opciones)
        resultado = comprobar_resultado(herramienta.ejecutar(archivos, carpeta, validadas), carpeta)
    except ErrorHerramienta as error:
        codigo = error.codigo
    except Exception:
        codigo = "desconocido"
    if codigo is not None:
        # Se lanza fuera del except para no arrastrar __cause__ ni __context__: la excepción
        # original (o la causa de un ErrorHerramienta de la herramienta) puede llevar rutas.
        raise ErrorHerramienta(codigo)
    return resultado
