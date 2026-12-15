"""Integración: PDF raros por la API, con el proceso real de cada trabajo (en Linux, aislado
con Landlock y seccomp y con sus límites de memoria y CPU, como en la CI).

Si pikepdf necesitara algo que el aislamiento no deja (una biblioteca o un módulo que se cargue
tarde, en el camino de un error poco corriente), el código sería `desconocido` y no el esperado.
"""

import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.main import crear_app

PDF = {"Content-Type": "application/pdf"}
MARCA = "historial-clinico-ñ-6612"
HERRAMIENTA = "ejemplo-servidor"
PAGINAS_MAXIMAS = 300  # las de `ejemplo-servidor`

CATALOGO = b"<< /Type /Catalog /Pages 2 0 R >>"
PAGINA = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 10 10] /Marca (" + MARCA.encode() + b") >>"


# Los PDF salen del fixture `pdfs` (`p` en los casos).


def con_pikepdf(p: Any, paginas: int, **guardar: Any) -> bytes:
    return p.con_pikepdf(paginas, titulo=MARCA, **guardar)


def misma_pagina(p: Any, veces: int) -> bytes:
    return p.a_mano(
        [CATALOGO, b"<< /Type /Pages /Kids [" + b"3 0 R " * veces + b"] /Count 1 >>", PAGINA]
    )


def count_mentiroso(p: Any, paginas: int) -> bytes:
    hijos = b" ".join(b"%d 0 R" % n for n in range(3, 3 + paginas))
    return p.a_mano(
        [CATALOGO, b"<< /Type /Pages /Kids [" + hijos + b"] /Count 1 >>"] + [PAGINA] * paginas
    )


def sin_tabla_de_referencias(p: Any) -> bytes:
    datos = p.a_mano([CATALOGO, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", PAGINA])
    return datos[: datos.index(b"xref")] + b"%%EOF\n"


CASOS: dict[str, tuple[Callable[[Any], bytes], str | None]] = {
    "justo-en-el-limite-de-paginas": (lambda p: con_pikepdf(p, PAGINAS_MAXIMAS), None),
    "xref-que-qpdf-reconstruye": (sin_tabla_de_referencias, None),
    "count-mentiroso-por-debajo": (
        lambda p: count_mentiroso(p, PAGINAS_MAXIMAS + 1),
        "demasiadas-paginas",
    ),
    "misma-pagina-una-vez-de-mas": (
        lambda p: misma_pagina(p, PAGINAS_MAXIMAS + 1),
        "demasiadas-paginas",
    ),
    "paginas-en-ciclo": (
        lambda p: p.a_mano(
            [
                CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Pages /Parent 2 0 R /Kids [2 0 R] /Count 1 >>",
            ]
        ),
        "pdf-danado",
    ),
    "aes-256-solo-propietario": (
        lambda p: con_pikepdf(p, 1, encryption=pikepdf.Encryption(owner="o", user="", R=6)),
        "pdf-protegido",
    ),
    "rc4-128-solo-propietario": (
        lambda p: con_pikepdf(
            p, 1, encryption=pikepdf.Encryption(owner="o", user="", R=3, aes=False, metadata=False)
        ),
        "pdf-protegido",
    ),
    "adobe-pubsec": (
        lambda p: p.a_mano(
            [
                CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                PAGINA,
                b"<< /Filter /Adobe.PubSec /SubFilter /adbe.pkcs7.s5 /V 4 /R 4 /Length 128"
                b" /Recipients [<3082>] >>",
            ],
            b"/Encrypt 4 0 R /ID [<0102030405060708><0102030405060708>] ",
        ),
        "pdf-danado",
    ),
    "exe-con-un-pdf-dentro": (
        lambda p: b"MZ\x90\x00" + b"\x00" * 60 + con_pikepdf(p, 1),
        "no-es-pdf",
    ),
}


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, Any]:
    limite = time.monotonic() + 90
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _procesar(tmp_path: Path, datos: bytes) -> dict[str, Any]:
    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base"))) as cliente:
        respuesta = cliente.post(
            "/api/trabajos", params={"herramienta": HERRAMIENTA}, content=datos, headers=PDF
        )
        assert respuesta.status_code == 202, respuesta.text
        return _esperar_fin(cliente, respuesta.json()["id"])


@pytest.mark.parametrize("caso", list(CASOS))
def test_un_pdf_raro_acaba_con_su_codigo_dentro_del_trabajo_aislado(
    caso: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    pdfs: Any,
) -> None:
    fabricar, codigo = CASOS[caso]
    with caplog.at_level(logging.DEBUG):
        estado = _procesar(tmp_path, fabricar(pdfs))
    if codigo is None:
        assert estado["estado"] == "terminado", estado
    else:
        assert (estado["estado"], estado["codigo"]) == ("error", codigo)
    salida, errores = capfd.readouterr()
    servidor = " | ".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx2", "httpcore2"))
    )
    for texto in (salida, errores, servidor):
        assert MARCA not in texto
        assert "qpdf" not in texto.lower()


@pytest.mark.skipif(sys.platform != "linux", reason="Los límites del trabajo solo van en Linux")
def test_un_pdf_pequeno_que_repite_una_pagina_un_millon_de_veces_es_demasiadas_paginas(
    tmp_path: Path, pdfs: Any
) -> None:
    """6 MB, muy por debajo del tamaño máximo: qpdf hace una copia de la página por cada
    referencia (unos 2 GB de memoria para contarlas). Debe acabar como `demasiadas-paginas`,
    no agotar la memoria del trabajo y salir como `desconocido`."""
    estado = _procesar(tmp_path, misma_pagina(pdfs, 1_000_000))
    assert (estado["estado"], estado["codigo"]) == ("error", "demasiadas-paginas")


def test_una_pagina_repetida_50_000_veces_es_demasiadas_paginas_en_cualquier_sistema(
    tmp_path: Path, pdfs: Any
) -> None:
    """La versión pequeña de la anterior, que corre también fuera de Linux (sin límites de
    memoria): 300 KB y muy por encima de las 300 páginas."""
    estado = _procesar(tmp_path, misma_pagina(pdfs, 50_000))
    assert (estado["estado"], estado["codigo"]) == ("error", "demasiadas-paginas")
