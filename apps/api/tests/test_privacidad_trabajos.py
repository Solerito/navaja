"""Un trabajo completo no deja en los registros ni el nombre, ni el contenido, ni el id."""

import logging
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.main import crear_app

CrearPdf = Callable[..., Path]

NOMBRE = "nombre-muy-concreto-ñ"
CONTENIDO = b"MARCA-DE-CONTENIDO-7731"


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> None:
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        if cliente.get(f"/api/trabajos/{id_trabajo}").json()["estado"] in ("terminado", "error"):
            return
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _registros_del_servidor(caplog: pytest.LogCaptureFixture) -> str:
    """Todo lo registrado menos lo del cliente de pruebas (httpx2), que no es el servidor."""
    return "\n".join(
        f"{r.name} {r.getMessage()}"
        for r in caplog.records
        if not r.name.startswith(("httpx2", "httpcore2"))
    )


@pytest.mark.parametrize("cuerpo", ["pdf", "falso"])
def test_los_registros_solo_llevan_lo_permitido(
    cuerpo: str,
    tmp_path: Path,
    pdf_de_prueba: CrearPdf,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    pdf = pdf_de_prueba().read_bytes()
    # El contenido marcado va dentro del PDF (un comentario tras la cabecera) o en uno falso.
    datos = (
        pdf.replace(b"\n", b"\n%" + CONTENIDO + b"\n", 1) if cuerpo == "pdf" else b"MZ" + CONTENIDO
    )
    config = Config(carpeta_trabajos=tmp_path / "trabajos")
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(config)) as cliente:
        respuesta = cliente.post(
            "/api/trabajos",
            params={"herramienta": "ejemplo-servidor", "nombre": f"{NOMBRE}.pdf"},
            content=datos,
            headers={
                "Content-Type": "application/pdf",
                "Content-Disposition": f'attachment; filename="{NOMBRE}.pdf"'.encode(),
            },
        )
        id_trabajo = respuesta.json()["id"]
        _esperar_fin(cliente, id_trabajo)
        if cuerpo == "pdf":
            descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
            assert CONTENIDO in descarga.content

    salida, errores = capfd.readouterr()
    for texto in (_registros_del_servidor(caplog), salida, errores):
        assert NOMBRE not in texto
        assert CONTENIDO.decode() not in texto
        assert id_trabajo not in texto
        assert str(tmp_path) not in texto

    # Sí queda la línea permitida: herramienta, tamaño, páginas, duración y resultado. En Linux,
    # el mismo registro lleva al arrancar los avisos fijos de Landlock y seccomp (revisados
    # arriba como el resto): aquí solo cuentan las líneas de trabajo.
    lineas = [
        r.getMessage()
        for r in caplog.records
        if r.name == "navaja.trabajos" and r.getMessage().startswith("trabajo ")
    ]
    esperado = "terminado" if cuerpo == "pdf" else "no-es-pdf"
    assert len(lineas) == 1
    assert lineas[0].startswith(f"trabajo herramienta=ejemplo-servidor tamano={len(datos)} ")
    assert lineas[0].endswith(f"resultado={esperado}")


def test_un_rechazo_tampoco_registra_el_contenido(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = Config(carpeta_trabajos=tmp_path / "trabajos", tamano_maximo_bytes=10)
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(config)) as cliente:
        respuesta = cliente.post(
            "/api/trabajos?herramienta=ejemplo-servidor",
            content=b"%PDF-" + CONTENIDO,
            headers={"Content-Type": "application/pdf"},
        )
    assert respuesta.status_code == 413
    assert CONTENIDO.decode() not in _registros_del_servidor(caplog)
    assert "resultado=demasiado-grande" in _registros_del_servidor(caplog)
