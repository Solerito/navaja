"""Excepciones sin controlar: respuesta fija y nada del trabajo en los registros."""

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from navaja_api.config import Config
from navaja_api.main import crear_app
from navaja_api.seguridad.errores import CapturarErrores
from navaja_api.trabajos.gestor import GestorTrabajos

CrearPdf = Callable[..., Path]
URL = "/api/trabajos?herramienta=ejemplo-servidor"
PDF = {"Content-Type": "application/pdf"}


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> None:
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        if cliente.get(f"/api/trabajos/{id_trabajo}").json()["estado"] in ("terminado", "error"):
            return
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def test_si_el_resultado_desaparece_antes_de_enviarlo_no_se_registra_ni_el_id_ni_la_ruta(
    tmp_path: Path,
    pdf_de_prueba: CrearPdf,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    base = tmp_path / "trabajos"
    # Con el valor por defecto, TestClient relanzaría lo que saliera de la app, como uvicorn
    # lo registraría: si no lanza nada, no hay nada que registrar.
    with TestClient(crear_app(Config(carpeta_trabajos=base))) as cliente:
        respuesta = cliente.post(URL, content=pdf_de_prueba().read_bytes(), headers=PDF)
        id_trabajo = respuesta.json()["id"]
        _esperar_fin(cliente, id_trabajo)
        gestor: GestorTrabajos = cliente.app.state.trabajos  # type: ignore[attr-defined]
        trabajo = gestor.obtener(id_trabajo)
        assert trabajo is not None and trabajo.resultado is not None
        ruta = trabajo.resultado.ruta
        # Como si la limpieza borrara la carpeta mientras se prepara la descarga: Starlette
        # lanza `RuntimeError("File at path <ruta> does not exist.")`.
        ruta.unlink()
        respuesta = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")

    assert respuesta.status_code == 500
    assert respuesta.json() == {"codigo": "desconocido"}
    assert respuesta.headers["cache-control"] == "no-store"
    # Fuera los del cliente de pruebas (httpx2 apunta cada URL que pide): no son del servidor.
    del_servidor = "\n".join(
        f"{r.name} {r.getMessage()} {r.exc_text or ''}"
        for r in caplog.records
        if not r.name.startswith(("httpx2", "httpcore2"))
    )
    assert "Error sin controlar en una petición." in del_servidor
    assert all(r.exc_info is None for r in caplog.records)
    salida, errores = capfd.readouterr()
    for texto in (del_servidor, salida, errores):
        assert id_trabajo not in texto
        assert str(ruta) not in texto
        assert "Traceback" not in texto
        assert "does not exist" not in texto


async def _llamar(app: Callable[..., object], scope: Scope) -> list[Message]:
    enviados: list[Message] = []

    async def recibir() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def enviar(mensaje: Message) -> None:
        enviados.append(mensaje)

    await CapturarErrores(app)(scope, recibir, enviar)  # type: ignore[arg-type]
    return enviados


def test_sin_cabeceras_enviadas_responde_500_con_codigo(caplog: pytest.LogCaptureFixture) -> None:
    async def falla(_: Scope, __: Receive, ___: Send) -> None:
        raise RuntimeError("secreto /trabajos/llave/resultado.pdf")

    enviados = asyncio.run(_llamar(falla, {"type": "http"}))
    assert [m["type"] for m in enviados] == ["http.response.start", "http.response.body"]
    assert enviados[0]["status"] == 500
    assert enviados[1]["body"] == b'{"codigo":"desconocido"}'
    assert "secreto" not in caplog.text
    assert "llave" not in caplog.text


def test_con_cabeceras_ya_enviadas_solo_termina(caplog: pytest.LogCaptureFixture) -> None:
    async def falla_a_medias(_: Scope, __: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"%PDF", "more_body": True})
        raise RuntimeError("secreto")

    enviados = asyncio.run(_llamar(falla_a_medias, {"type": "http"}))
    # Ninguna segunda respuesta encima de la que ya había empezado.
    assert [m["type"] for m in enviados] == ["http.response.start", "http.response.body"]
    assert enviados[0]["status"] == 200
    assert "secreto" not in caplog.text


def test_el_arranque_no_se_toca() -> None:
    # Un fallo al arrancar (configuración mal escrita) debe seguir parando el servidor.
    async def falla(_: Scope, __: Receive, ___: Send) -> None:
        raise ValueError("arranque")

    with pytest.raises(ValueError, match="arranque"):
        asyncio.run(_llamar(falla, {"type": "lifespan"}))
