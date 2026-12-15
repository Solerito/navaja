"""Validación con pikepdf ante PDF raros que no cubre `test_validacion.py`: árboles de páginas
con `/Count` mentiroso o nodos repetidos, tablas de referencias rotas que qpdf repara, cifrados
poco corrientes y referencias duplicadas a la misma página.

Todos los PDF se generan aquí, a mano o con pikepdf, con el fixture `pdfs` (`p` en los casos).
"""

import logging
import traceback
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from navaja_api.herramientas.comprimir import comprimir
from navaja_api.herramientas.contrato import (
    MENSAJES,
    Entrada,
    ErrorHerramienta,
    Ficha,
    Limites,
    ejecutar_herramienta,
)
from navaja_api.seguridad.validacion import abrir_pdf, validar_entrada

NOMBRE = "nómina de marzo-ñ 7781"
PAGINAS_MAXIMAS = 3

_FICHA = Ficha(
    id="validacion-bordes",
    donde="servidor",
    entrada=Entrada(minimo_archivos=1, maximo_archivos=3),
    limites=Limites(tamano_maximo_bytes=1024 * 1024, paginas_maximas=PAGINAS_MAXIMAS),
)

CATALOGO = b"<< /Type /Catalog /Pages 2 0 R >>"
PAGINA = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 10 10] >>"
ID = b"/ID [<0102030405060708><0102030405060708>] "


def kids(*numeros: int) -> bytes:
    return b"[" + b" ".join(b"%d 0 R" % n for n in numeros) + b"]"


def paginas_con_count(p: Any, paginas: int, count: int) -> bytes:
    """Árbol de una sola hoja con `paginas` páginas distintas y un `/Count` que dice otra cosa."""
    hijos = kids(*range(3, 3 + paginas))
    return p.a_mano(
        [CATALOGO, b"<< /Type /Pages /Kids " + hijos + b" /Count %d >>" % count]
        + [PAGINA] * paginas
    )


def misma_pagina(p: Any, veces: int) -> bytes:
    """Un `/Kids` que apunta `veces` veces a la misma página (qpdf hace una copia por cada una)."""
    return p.a_mano(
        [CATALOGO, b"<< /Type /Pages /Kids [" + b"3 0 R " * veces + b"] /Count 1 >>", PAGINA]
    )


def una_pagina(p: Any) -> bytes:
    return p.a_mano([CATALOGO, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", PAGINA])


def cifrado(p: Any, diccionario: bytes) -> bytes:
    """Una página con `/Encrypt` apuntando a `diccionario`."""
    return p.a_mano(
        [CATALOGO, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", PAGINA, diccionario],
        b"/Encrypt 4 0 R " + ID,
    )


# --- Reparables: qpdf los abre con avisos y valen -------------------------------------------


def _xref_con_offsets_falsos(p: Any) -> bytes:
    datos = una_pagina(p)
    # Todos los desplazamientos de la tabla apuntan a sitios donde no hay objetos.
    inicio = datos.index(b"xref")
    tabla = [
        b"0000000001 00000 n " if linea.endswith(b" n ") else linea
        for linea in datos[inicio:].split(b"\n")
    ]
    return datos[:inicio] + b"\n".join(tabla)


REPARABLES: dict[str, Callable[[Any], bytes]] = {
    "xref-con-offsets-falsos": _xref_con_offsets_falsos,
    "sin-tabla-de-referencias": lambda p: (
        una_pagina(p)[: una_pagina(p).index(b"xref")] + b"%%EOF\n"
    ),
    "startxref-fuera-del-archivo": lambda p: una_pagina(p).replace(
        b"startxref\n", b"startxref\n99999"
    ),
    "sin-eof": lambda p: una_pagina(p).removesuffix(b"%%EOF\n"),
    "count-mayor-que-las-paginas": lambda p: paginas_con_count(p, 1, 1000),
    "count-negativo": lambda p: paginas_con_count(p, 1, -5),
}


@pytest.mark.parametrize("caso", list(REPARABLES))
def test_un_pdf_roto_que_qpdf_repara_pasa_con_sus_paginas_reales(
    caso: str, tmp_path: Path, pdfs: Any
) -> None:
    archivo = tmp_path / f"{NOMBRE}.pdf"
    archivo.write_bytes(REPARABLES[caso](pdfs))
    validar_entrada(_FICHA, [archivo])
    with abrir_pdf(archivo) as pdf:
        assert len(pdf.pages) == 1


# --- Rechazos -------------------------------------------------------------------------------

RECHAZOS: dict[str, tuple[Callable[[Any], bytes], str]] = {
    # El límite se aplica a las páginas reales, no a lo que diga /Count.
    "count-menor-que-las-paginas": (
        lambda p: paginas_con_count(p, PAGINAS_MAXIMAS + 1, 1),
        "demasiadas-paginas",
    ),
    "misma-pagina-repetida-mas-que-el-limite": (
        lambda p: misma_pagina(p, PAGINAS_MAXIMAS + 1),
        "demasiadas-paginas",
    ),
    "ciclo-a-dos-niveles": (
        lambda p: p.a_mano(
            [
                CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Pages /Parent 2 0 R /Kids [2 0 R] /Count 1 >>",
            ]
        ),
        "pdf-danado",
    ),
    "ciclo-junto-a-una-pagina": (
        lambda p: p.a_mano(
            [
                CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
                PAGINA,
                b"<< /Type /Pages /Parent 2 0 R /Kids [2 0 R] /Count 1 >>",
            ]
        ),
        "pdf-danado",
    ),
    # Un nodo intermedio repetido multiplicaría las páginas (1000³ con tres niveles en 18 KB):
    # qpdf lo trata como un bucle.
    "nodo-intermedio-repetido": (
        lambda p: p.a_mano(
            [CATALOGO]
            + [
                b"<< /Type /Pages /Kids [" + b"%d 0 R " % (n + 1) * 1000 + b"] /Count 1 >>"
                for n in (2, 3, 4)
            ]
            + [PAGINA]
        ),
        "pdf-danado",
    ),
    "arbol-muy-profundo": (
        lambda p: p.a_mano(
            [CATALOGO]
            + [b"<< /Type /Pages /Kids [%d 0 R] /Count 1 >>" % (n + 1) for n in range(2, 5002)]
            + [b"<< /Type /Page /MediaBox [0 0 1 1] >>"]
        ),
        "pdf-danado",
    ),
    "pages-que-es-una-pagina": (
        lambda p: p.a_mano([CATALOGO, b"<< /Type /Page /MediaBox [0 0 1 1] >>"]),
        "pdf-danado",
    ),
    "rc4-128-solo-propietario": (
        lambda p: p.con_pikepdf(
            1, encryption=pikepdf.Encryption(owner="o", user="", R=3, aes=False, metadata=False)
        ),
        "pdf-protegido",
    ),
    "aes-128-solo-propietario": (
        lambda p: p.con_pikepdf(
            1, encryption=pikepdf.Encryption(owner="o", user="", R=4, aes=True)
        ),
        "pdf-protegido",
    ),
    "aes-256-con-contrasena-de-apertura": (
        lambda p: p.con_pikepdf(
            1, encryption=pikepdf.Encryption(owner="o", user="u", R=6, aes=True)
        ),
        "pdf-protegido",
    ),
    "cifrado-estandar-con-claves-basura": (
        lambda p: cifrado(p, b"<< /Filter /Standard /V 2 /R 3 /O (x) /U (y) /P -4 /Length 128 >>"),
        "pdf-protegido",
    ),
    # qpdf no conoce estos cifrados: hoy salen como `pdf-danado` (anotado en docs/tareas.md).
    "cifrado-con-certificado-adobe-pubsec": (
        lambda p: cifrado(
            p,
            b"<< /Filter /Adobe.PubSec /SubFilter /adbe.pkcs7.s5 /V 4 /R 4 /Length 128"
            b" /Recipients [<3082>] >>",
        ),
        "pdf-danado",
    ),
    "cifrado-con-filtro-inventado": (
        lambda p: cifrado(p, b"<< /Filter /Inventado /V 2 /R 3 /Length 128 >>"),
        "pdf-danado",
    ),
    "encrypt-que-no-es-diccionario": (lambda p: cifrado(p, b"42"), "pdf-danado"),
    "pdf-2-0-con-basura": (lambda _: b"%PDF-2.0\n" + b"\xff\xfe" * 3000, "pdf-danado"),
    "zip-renombrado": (lambda _: b"PK\x03\x04" + b"\x00" * 100, "no-es-pdf"),
    # Criterio de publicación: «un .exe renombrado a .pdf se rechaza». Con un PDF dentro, igual.
    "exe-con-un-pdf-dentro": (lambda p: b"MZ\x90\x00" + b"\x00" * 60 + una_pagina(p), "no-es-pdf"),
    "archivo-vacio": (lambda _: b"", "no-es-pdf"),
}


def _codigo(archivos: list[Path]) -> str:
    with pytest.raises(ErrorHerramienta) as error:
        validar_entrada(_FICHA, archivos)
    return error.value.codigo


@pytest.mark.parametrize("caso", list(RECHAZOS))
def test_cada_pdf_raro_da_su_codigo(caso: str, tmp_path: Path, pdfs: Any) -> None:
    fabricar, esperado = RECHAZOS[caso]
    archivo = tmp_path / f"{NOMBRE}.pdf"
    archivo.write_bytes(fabricar(pdfs))
    assert _codigo([archivo]) == esperado


def test_la_misma_pagina_repetida_hasta_el_limite_pasa(tmp_path: Path, pdfs: Any) -> None:
    archivo = tmp_path / "repetida.pdf"
    archivo.write_bytes(misma_pagina(pdfs, PAGINAS_MAXIMAS))
    validar_entrada(_FICHA, [archivo])


def test_varios_archivos_que_suman_mas_del_limite_aunque_ninguno_lo_pase(
    tmp_path: Path,
    pdfs: Any,
) -> None:
    uno = tmp_path / "uno.pdf"
    uno.write_bytes(pdfs.con_pikepdf(1))
    dos = tmp_path / "dos.pdf"
    dos.write_bytes(pdfs.con_pikepdf(2))
    # 1 + 2 = 3 cabe; 1 + 2 + 1 = 4 no.
    validar_entrada(_FICHA, [uno, dos])
    assert _codigo([uno, dos, uno]) == "demasiadas-paginas"


def test_un_archivo_danado_detras_de_otros_validos_se_detecta(tmp_path: Path, pdfs: Any) -> None:
    bueno = tmp_path / "bueno.pdf"
    bueno.write_bytes(pdfs.con_pikepdf(1))
    malo = tmp_path / "malo.pdf"
    malo.write_bytes(b"%PDF-1.7\n" + b"x" * 300)
    assert _codigo([bueno, bueno, malo]) == "pdf-danado"


def test_un_protegido_entre_validos_se_detecta(tmp_path: Path, pdfs: Any) -> None:
    bueno = tmp_path / "bueno.pdf"
    bueno.write_bytes(pdfs.con_pikepdf(1))
    protegido = tmp_path / "protegido.pdf"
    protegido.write_bytes(RECHAZOS["aes-128-solo-propietario"][0](pdfs))
    assert _codigo([bueno, protegido]) == "pdf-protegido"


# --- Privacidad de los errores nuevos -------------------------------------------------------


@pytest.mark.parametrize("caso", [c for c, (_, e) in RECHAZOS.items() if e != "no-es-pdf"])
def test_el_error_de_un_pdf_raro_no_lleva_ruta_ni_mensaje_de_pikepdf(
    caso: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    pdfs: Any,
) -> None:
    archivo = tmp_path / f"{NOMBRE}.pdf"
    archivo.write_bytes(RECHAZOS[caso][0](pdfs))
    with (
        caplog.at_level(logging.DEBUG),
        warnings.catch_warnings(record=True) as avisos,
        pytest.raises(ErrorHerramienta) as error,
    ):
        warnings.simplefilter("always")
        validar_entrada(_FICHA, [archivo])
    excepcion = error.value
    assert (excepcion.__cause__, excepcion.__context__) == (None, None)
    assert str(excepcion) == MENSAJES[excepcion.codigo]
    traza = "".join(traceback.format_exception(excepcion))
    salida, errores = capfd.readouterr()
    for texto in (traza, caplog.text, salida, errores):
        assert NOMBRE not in texto
        assert str(tmp_path) not in texto
        assert "qpdf" not in texto.lower()
    assert caplog.records == []
    assert avisos == []


def test_por_ejecutar_herramienta_el_error_tampoco_lleva_causa(
    tmp_path: Path, carpeta_trabajo: Path, capfd: pytest.CaptureFixture[str], pdfs: Any
) -> None:
    # `comprimir` abre la entrada otra vez con pikepdf; el error que sale del contrato tampoco
    # arrastra la excepción de pikepdf.
    archivo = tmp_path / f"{NOMBRE}.pdf"
    archivo.write_bytes(RECHAZOS["ciclo-a-dos-niveles"][0](pdfs))
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [archivo], carpeta_trabajo, {})
    excepcion = error.value
    assert excepcion.codigo == "pdf-danado"
    assert (excepcion.__cause__, excepcion.__context__) == (None, None)
    traza = "".join(traceback.format_exception(excepcion))
    salida, errores = capfd.readouterr()
    for texto in (traza, salida, errores):
        assert NOMBRE not in texto
        assert str(tmp_path) not in texto
