"""Integración: la validación de la tarea 11 por la API, con las rutas reales de trabajos y el
proceso real de cada trabajo (aislado con Landlock y seccomp en Linux, como en la CI).

La validación corre dentro del proceso del trabajo: si pikepdf no pudiera cargarse o leer con
el aislamiento puesto, el PDF válido acabaría en `desconocido` y estas pruebas fallarían.
"""

import io
import logging
import random
import time
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas.comprimir import comprimir
from navaja_api.main import crear_app

PDF = {"Content-Type": "application/pdf"}
MARCA = "contenido-reservado-ñ-3390"


def bytes_pdf(pdfs: Any, paginas: int, **guardar: Any) -> bytes:
    """Con el fixture `pdfs`: `paginas` páginas en blanco y la marca en el título."""
    return pdfs.con_pikepdf(paginas, titulo=MARCA, **guardar)


def _app(tmp_path: Path) -> TestClient:
    return TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base")))


def _crear(cliente: TestClient, herramienta: str, datos: bytes) -> str:
    respuesta = cliente.post(
        "/api/trabajos", params={"herramienta": herramienta}, content=datos, headers=PDF
    )
    assert respuesta.status_code == 202, respuesta.text
    return respuesta.json()["id"]


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, Any]:
    limite = time.monotonic() + 90
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def test_un_pdf_valido_se_sube_y_se_descarga(tmp_path: Path, pdfs: Any) -> None:
    datos = bytes_pdf(pdfs, 3)
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, "ejemplo-servidor", datos)
        estado = _esperar_fin(cliente, id_trabajo)
        assert estado["estado"] == "terminado", estado
        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert descarga.status_code == 200
    assert descarga.content == datos


# Cada caso recibe el fixture `pdfs`.
ERRORES: dict[str, tuple[Callable[[Any], bytes], str]] = {
    "contrasena-de-apertura": (
        lambda p: bytes_pdf(p, 1, encryption=pikepdf.Encryption(owner="o", user="u")),
        "pdf-protegido",
    ),
    "solo-propietario": (
        lambda p: bytes_pdf(p, 1, encryption=pikepdf.Encryption(owner="o", user="")),
        "pdf-protegido",
    ),
    "danado": (lambda _: b"%PDF-1.7\n" + MARCA.encode() * 200, "pdf-danado"),
    "truncado": (lambda p: bytes_pdf(p, 2)[:60], "pdf-danado"),
    "demasiadas-paginas": (
        lambda p: bytes_pdf(p, comprimir.ficha.limites.paginas_maximas + 1),
        "demasiadas-paginas",
    ),
    "sin-paginas": (lambda p: bytes_pdf(p, 0), "sin-paginas"),
    "exe-renombrado": (lambda _: b"MZ\x90\x00" + MARCA.encode() + b"\x00" * 400, "no-es-pdf"),
}


@pytest.mark.parametrize("herramienta", ["comprimir", "ejemplo-servidor"])
@pytest.mark.parametrize("caso", list(ERRORES))
def test_cada_entrada_mala_acaba_con_su_codigo_en_el_estado(
    caso: str,
    herramienta: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    pdfs: Any,
) -> None:
    # La validación es común: falla igual en `comprimir` (antes de lanzar Ghostscript, así que
    # no hace falta tenerlo) que en la herramienta de ejemplo.
    fabricar, codigo = ERRORES[caso]
    with caplog.at_level(logging.DEBUG), _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, herramienta, fabricar(pdfs))
        estado = _esperar_fin(cliente, id_trabajo)
        assert (estado["estado"], estado["codigo"]) == ("error", codigo)
        # El trabajo con error se queda sin archivos y no hay nada que descargar.
        assert list((tmp_path / "base" / id_trabajo).glob("*")) == []
        assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").status_code != 200
    salida, errores = capfd.readouterr()
    servidor = " | ".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx2", "httpcore2"))
    )
    for texto in (salida, errores, servidor):
        assert MARCA not in texto
        assert id_trabajo not in texto
        assert "qpdf" not in texto.lower()
    assert f"herramienta={herramienta}" in servidor


@pytest.mark.usefixtures("ghostscript")
def test_con_gs_un_pdf_firmado_se_comprime_y_avisa(tmp_path: Path) -> None:
    lado = 600
    with pikepdf.new() as pdf:
        imagen = pdf.make_stream(
            zlib.compress(random.Random(9).randbytes(lado * lado * 3), 1),
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=lado,
            Height=lado,
            ColorSpace=pikepdf.Name.DeviceRGB,
            BitsPerComponent=8,
            Filter=pikepdf.Name.FlateDecode,
        )
        pagina = pdf.add_blank_page(page_size=(200, 200))
        pagina.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=imagen))
        pagina.Contents = pdf.make_stream(b"q 100 0 0 100 50 50 cm /Im0 Do Q")
        campo = pdf.make_indirect(
            pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("f"), V=pikepdf.Dictionary())
        )
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]))
        salida = io.BytesIO()
        pdf.save(salida)
    datos = salida.getvalue()
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, "comprimir", datos)
        estado = _esperar_fin(cliente, id_trabajo)
        assert (estado["estado"], estado["aviso"]) == ("terminado", "firma-invalidada"), estado
        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert 'filename="comprimido.pdf"' in descarga.headers["content-disposition"]
    assert len(descarga.content) < len(datos)
