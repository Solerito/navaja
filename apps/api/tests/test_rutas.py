"""Pruebas generales de las rutas de la aplicación."""

import pytest
from fastapi.testclient import TestClient

from navaja_api.main import app

cliente = TestClient(app)


def test_ruta_inexistente_devuelve_404() -> None:
    respuesta = cliente.get("/api/no-existe")

    assert respuesta.status_code == 404


@pytest.mark.parametrize("ruta", ["/docs", "/redoc", "/openapi.json"])
def test_documentacion_automatica_desactivada(ruta: str) -> None:
    """Las páginas de documentación de FastAPI cargan recursos de terceros."""
    respuesta = cliente.get(ruta)

    assert respuesta.status_code == 404
