"""Pruebas del registro de herramientas."""

import pytest

from navaja_api.herramientas.ejemplo_servidor import EjemploServidor, ejemplo_servidor
from navaja_api.herramientas.registro import construir_registro, obtener


def test_obtener_devuelve_la_herramienta() -> None:
    assert obtener("ejemplo-servidor") is ejemplo_servidor


def test_obtener_un_id_inexistente_devuelve_none() -> None:
    assert obtener("no-existe") is None


def test_un_id_repetido_lanza_value_error() -> None:
    with pytest.raises(ValueError, match="repetido"):
        construir_registro((EjemploServidor(), EjemploServidor()))
