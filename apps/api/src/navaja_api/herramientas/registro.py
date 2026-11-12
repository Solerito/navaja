"""Registro de las herramientas de servidor activas."""

from collections.abc import Iterable
from typing import Any

from navaja_api.herramientas.contrato import Herramienta
from navaja_api.herramientas.ejemplo_servidor import ejemplo_servidor


def construir_registro(herramientas: Iterable[Herramienta[Any]]) -> dict[str, Herramienta[Any]]:
    """Indexa las herramientas por id. Un id repetido es un error de programación."""
    registro: dict[str, Herramienta[Any]] = {}
    for herramienta in herramientas:
        id_herramienta = herramienta.ficha.id
        if id_herramienta in registro:
            raise ValueError(f"Id de herramienta repetido: {id_herramienta}")
        registro[id_herramienta] = herramienta
    return registro


# Añadir una herramienta es crear su carpeta y apuntarla aquí.
HERRAMIENTAS: dict[str, Herramienta[Any]] = construir_registro((ejemplo_servidor,))


def obtener(id: str) -> Herramienta[Any] | None:
    return HERRAMIENTAS.get(id)
