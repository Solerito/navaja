"""Pruebas de la ruta de salud."""

from fastapi.testclient import TestClient

from navaja_api.main import app

cliente = TestClient(app)


def test_salud_responde_ok() -> None:
    respuesta = cliente.get("/api/salud")

    assert respuesta.status_code == 200
    assert respuesta.json() == {"estado": "ok"}


def test_salud_solo_admite_get() -> None:
    respuesta = cliente.post("/api/salud")

    assert respuesta.status_code == 405
    assert respuesta.headers["allow"] == "GET"
