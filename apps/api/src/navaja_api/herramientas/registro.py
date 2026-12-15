"""Registro de las herramientas de servidor."""

import os
from collections.abc import Iterable
from typing import Any

from navaja_api.herramientas.comprimir import comprimir
from navaja_api.herramientas.contrato import Herramienta
from navaja_api.herramientas.ejemplo_servidor import ejemplo_servidor
from navaja_api.herramientas.pdf_a_markdown import pdf_a_markdown

# La herramienta de ejemplo solo se publica si esta variable vale «1» (local, CI y pruebas):
# en producción no debe haber una ruta que copie archivos de cualquiera.
VARIABLE_EJEMPLO = "NAVAJA_HERRAMIENTA_EJEMPLO"


def construir_registro(herramientas: Iterable[Herramienta[Any]]) -> dict[str, Herramienta[Any]]:
    """Indexa las herramientas por id. Un id repetido es un error de programación."""
    registro: dict[str, Herramienta[Any]] = {}
    for herramienta in herramientas:
        id_herramienta = herramienta.ficha.id
        if id_herramienta in registro:
            raise ValueError(f"Id de herramienta repetido: {id_herramienta}")
        registro[id_herramienta] = herramienta
    return registro


# Todas las herramientas que existen; las pruebas de contrato las recorren todas.
# Añadir una herramienta es crear su carpeta y apuntarla aquí.
HERRAMIENTAS: dict[str, Herramienta[Any]] = construir_registro(
    (ejemplo_servidor, comprimir, pdf_a_markdown)
)

# Las que solo se publican con `VARIABLE_EJEMPLO=1`.
_SOLO_CON_EJEMPLO = frozenset({ejemplo_servidor.ficha.id})


def ejemplo_activo() -> bool:
    return os.environ.get(VARIABLE_EJEMPLO, "").strip() == "1"


def obtener(id: str) -> Herramienta[Any] | None:
    """La herramienta publicada con ese id, o `None`. La variable se lee en cada llamada."""
    if id in _SOLO_CON_EJEMPLO and not ejemplo_activo():
        return None
    return HERRAMIENTAS.get(id)
