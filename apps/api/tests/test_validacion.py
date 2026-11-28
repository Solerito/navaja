"""Validación común con pikepdf: PDF de verdad, páginas, cifrado y privacidad de los errores.

Los PDF se generan con pikepdf (o a mano, los rotos) con el fixture `pdfs`, sin archivos de
referencia.
"""

import logging
import subprocess
import sys
import traceback
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from navaja_api.herramientas.contrato import (
    MENSAJES,
    Entrada,
    ErrorHerramienta,
    Ficha,
    Limites,
)
from navaja_api.seguridad.validacion import abrir_pdf, validar_entrada

NOMBRE = "expediente-confidencial-ñ-5521"
PAGINAS_MAXIMAS = 3

_FICHA = Ficha(
    id="validacion",
    donde="servidor",
    entrada=Entrada(minimo_archivos=1, maximo_archivos=3),
    limites=Limites(tamano_maximo_bytes=1024 * 1024, paginas_maximas=PAGINAS_MAXIMAS),
)


# Cada caso recibe el fixture `pdfs` (los generadores de `conftest.py`).
CASOS: dict[str, Callable[[Any], bytes]] = {
    "contrasena-de-apertura": lambda p: p.con_pikepdf(
        2, encryption=pikepdf.Encryption(owner="propietaria", user="usuaria")
    ),
    "solo-propietario": lambda p: p.con_pikepdf(
        2,
        encryption=pikepdf.Encryption(
            owner="propietaria", user="", allow=pikepdf.Permissions(extract=False)
        ),
    ),
    "aes-256-solo-propietario": lambda p: p.con_pikepdf(
        1, encryption=pikepdf.Encryption(owner="propietaria", user="", aes=True, R=6)
    ),
    "cabecera-y-basura": lambda _: b"%PDF-1.7\n" + bytes(range(256)) * 20,
    "solo-cabecera": lambda _: b"%PDF-",
    "truncado": lambda p: p.con_pikepdf(3)[:40],
    "sin-arbol-de-paginas": lambda p: p.a_mano([b"<< /Type /Catalog >>"]),
    "raiz-que-no-es-diccionario": lambda p: p.a_mano([b"[1 2 3]"]),
    "paginas-en-bucle": lambda p: p.a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>",
        ]
    ),
    "exe-renombrado": lambda _: b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 200,
    "cero-paginas": lambda p: p.con_pikepdf(0),
    "demasiadas-paginas": lambda p: p.con_pikepdf(PAGINAS_MAXIMAS + 1),
}
ESPERADO = {
    "contrasena-de-apertura": "pdf-protegido",
    "solo-propietario": "pdf-protegido",
    "aes-256-solo-propietario": "pdf-protegido",
    "cabecera-y-basura": "pdf-danado",
    "solo-cabecera": "pdf-danado",
    "truncado": "pdf-danado",
    "sin-arbol-de-paginas": "pdf-danado",
    "raiz-que-no-es-diccionario": "pdf-danado",
    "paginas-en-bucle": "pdf-danado",
    "exe-renombrado": "no-es-pdf",
    "cero-paginas": "sin-paginas",
    "demasiadas-paginas": "demasiadas-paginas",
}


def _escribir(carpeta: Path, datos: bytes, nombre: str = f"{NOMBRE}.pdf") -> Path:
    ruta = carpeta / nombre
    ruta.write_bytes(datos)
    return ruta


def _codigo(archivos: list[Path]) -> str:
    with pytest.raises(ErrorHerramienta) as error:
        validar_entrada(_FICHA, archivos)
    return error.value.codigo


@pytest.mark.parametrize("paginas", [1, 2, PAGINAS_MAXIMAS])
def test_un_pdf_valido_hasta_el_limite_de_paginas_pasa(
    paginas: int, tmp_path: Path, pdfs: Any
) -> None:
    validar_entrada(_FICHA, [_escribir(tmp_path, pdfs.con_pikepdf(paginas))])


def test_una_pagina_mas_que_el_limite_es_demasiadas_paginas(tmp_path: Path, pdfs: Any) -> None:
    archivo = _escribir(tmp_path, pdfs.con_pikepdf(PAGINAS_MAXIMAS + 1))
    assert _codigo([archivo]) == "demasiadas-paginas"


@pytest.mark.parametrize("caso", list(CASOS))
def test_cada_entrada_rara_da_su_codigo(caso: str, tmp_path: Path, pdfs: Any) -> None:
    assert _codigo([_escribir(tmp_path, CASOS[caso](pdfs))]) == ESPERADO[caso]


def test_las_paginas_se_suman_entre_todos_los_archivos(tmp_path: Path, pdfs: Any) -> None:
    dos = _escribir(tmp_path, pdfs.con_pikepdf(2), "dos.pdf")
    uno = _escribir(tmp_path, pdfs.con_pikepdf(1), "uno.pdf")
    validar_entrada(_FICHA, [dos, uno])
    assert _codigo([dos, dos]) == "demasiadas-paginas"


def test_sin_paginas_solo_si_ninguno_tiene(tmp_path: Path, pdfs: Any) -> None:
    vacio = _escribir(tmp_path, pdfs.con_pikepdf(0), "vacio.pdf")
    uno = _escribir(tmp_path, pdfs.con_pikepdf(1), "uno.pdf")
    validar_entrada(_FICHA, [vacio, uno])
    assert _codigo([vacio, vacio]) == "sin-paginas"


def test_un_pdf_que_qpdf_repara_con_avisos_vale(tmp_path: Path, pdfs: Any) -> None:
    # Cortado por la mitad, pikepdf aún encuentra las tres páginas reconstruyendo la tabla.
    datos = pdfs.con_pikepdf(3)
    archivo = _escribir(tmp_path, datos[: len(datos) // 2])
    with abrir_pdf(archivo) as pdf:
        assert pdf.get_warnings()
        assert len(pdf.pages) == 3
    validar_entrada(_FICHA, [archivo])


def test_las_comprobaciones_baratas_van_antes_que_pikepdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdfs: Any
) -> None:
    abiertos: list[Path] = []
    original = pikepdf.open

    def contar(ruta: Path, *args: object, **kwargs: object) -> pikepdf.Pdf:
        abiertos.append(ruta)
        return original(ruta, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(pikepdf, "open", contar)
    bueno = _escribir(tmp_path, pdfs.con_pikepdf(1), "bueno.pdf")
    exe = _escribir(tmp_path, CASOS["exe-renombrado"](pdfs), "exe.pdf")
    # El segundo no es un PDF: no se llega a abrir ninguno.
    assert _codigo([bueno, exe]) == "no-es-pdf"
    assert abiertos == []


def test_el_pdf_se_cierra_tras_validarlo(tmp_path: Path, pdfs: Any) -> None:
    # En Windows, un archivo abierto no se puede borrar: si se borra, estaba cerrado.
    archivo = _escribir(tmp_path, pdfs.con_pikepdf(1))
    validar_entrada(_FICHA, [archivo])
    archivo.unlink()
    protegido = _escribir(tmp_path, CASOS["solo-propietario"](pdfs))
    assert _codigo([protegido]) == "pdf-protegido"
    protegido.unlink()


# --- Árbol de páginas, recorrido antes de que qpdf lo cuente ---------------------------------

_CATALOGO = b"<< /Type /Catalog /Pages 2 0 R >>"
_PAGINA = b"<< /Type /Page /MediaBox [0 0 10 10] >>"


def _misma_pagina(pdfs: Any, veces: int) -> bytes:
    """Un `/Kids` que apunta `veces` veces a la misma página: qpdf hace una copia por cada una."""
    return pdfs.a_mano(
        [_CATALOGO, b"<< /Type /Pages /Kids [" + b"3 0 R " * veces + b"] >>", _PAGINA]
    )


ARBOLES: dict[str, tuple[Callable[[Any], bytes], str | None]] = {
    # 300 KB: sin el recorrido propio, qpdf haría 50 000 copias antes de mirar el límite.
    "misma-pagina-50-000-veces": (lambda p: _misma_pagina(p, 50_000), "demasiadas-paginas"),
    "misma-pagina-hasta-el-limite": (lambda p: _misma_pagina(p, PAGINAS_MAXIMAS), None),
    # Un /Kids más largo que lo que queda se corta aunque sus entradas no sean páginas.
    "kids-largo-sin-paginas": (
        lambda p: p.a_mano([_CATALOGO, b"<< /Type /Pages /Kids [" + b"null " * 50 + b"] >>"]),
        "demasiadas-paginas",
    ),
    # Como qpdf: lo que no es un diccionario (un nulo o un flujo) no es una página.
    "entradas-que-no-son-paginas": (
        lambda p: p.a_mano(
            [
                _CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R null 4 0 R] /Count 1 >>",
                _PAGINA,
                b"<< /Length 0 >>\nstream\n\nendstream",
            ]
        ),
        None,
    ),
    # El catálogo apunta a un nodo pequeño cuyo /Parent es la raíz de verdad: qpdf sube hasta
    # ella y contaría sus páginas.
    "raiz-de-verdad-por-parent": (
        lambda p: p.a_mano(
            [
                _CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R] /Parent 4 0 R >>",
                _PAGINA,
                b"<< /Type /Pages /Kids [" + b"3 0 R " * 50_000 + b"] >>",
            ]
        ),
        "demasiadas-paginas",
    ),
    "parent-en-bucle": (
        lambda p: p.a_mano(
            [_CATALOGO, b"<< /Type /Pages /Kids [3 0 R] /Parent 4 0 R >>", _PAGINA]
            + [b"<< /Type /Pages /Kids [3 0 R] /Parent 2 0 R >>"]
        ),
        None,
    ),
    # Dos nodos con el mismo /Kids (indirecto): qpdf lo trata como un bucle.
    "kids-compartido": (
        lambda p: p.a_mano(
            [
                _CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R 4 0 R] >>",
                b"<< /Type /Pages /Kids 5 0 R >>",
                b"<< /Type /Pages /Kids 5 0 R >>",
                b"[6 0 R]",
                _PAGINA,
            ]
        ),
        "pdf-danado",
    ),
    # Un nodo intermedio en dos ramas distintas (sin ser antepasado): también es un bucle.
    "nodo-intermedio-en-dos-ramas": (
        lambda p: p.a_mano(
            [
                _CATALOGO,
                b"<< /Type /Pages /Kids [3 0 R 4 0 R] >>",
                b"<< /Type /Pages /Kids [5 0 R] >>",
                b"<< /Type /Pages /Kids [5 0 R] >>",
                b"<< /Type /Pages /Kids [6 0 R] >>",
                _PAGINA,
            ]
        ),
        "pdf-danado",
    ),
}


@pytest.mark.parametrize("caso", list(ARBOLES))
def test_el_arbol_de_paginas_se_recorre_con_las_reglas_de_qpdf(
    caso: str, tmp_path: Path, pdfs: Any
) -> None:
    fabricar, esperado = ARBOLES[caso]
    archivo = _escribir(tmp_path, fabricar(pdfs))
    if esperado is None:
        validar_entrada(_FICHA, [archivo])
    else:
        assert _codigo([archivo]) == esperado


@pytest.mark.parametrize("caso", [c for c, (_, e) in ARBOLES.items() if e is None])
def test_lo_que_el_recorrido_deja_pasar_qpdf_lo_cuenta_igual(
    caso: str, tmp_path: Path, pdfs: Any
) -> None:
    # Los que pasan: qpdf los abre y les cuenta las mismas páginas que el recorrido.
    archivo = _escribir(tmp_path, ARBOLES[caso][0](pdfs))
    with abrir_pdf(archivo) as pdf:
        assert 1 <= len(pdf.pages) <= PAGINAS_MAXIMAS


def test_pasado_el_limite_qpdf_no_llega_a_contar_las_paginas(
    tmp_path: Path, pdfs: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # qpdf cuenta (y copia las repetidas) al pedir `pdf.pages` y, si se le deja, al abrir.
    aperturas: list[object] = []
    original = pikepdf.open

    def abrir(*args: Any, **kwargs: Any) -> pikepdf.Pdf:
        aperturas.append(kwargs.get("inherit_page_attributes", True))
        return original(*args, **kwargs)

    def contar(_: pikepdf.Pdf) -> object:
        raise AssertionError("qpdf no debe contar las páginas")

    monkeypatch.setattr(pikepdf, "open", abrir)
    monkeypatch.setattr(pikepdf.Pdf, "pages", property(contar))
    archivo = _escribir(tmp_path, _misma_pagina(pdfs, 50_000))
    assert _codigo([archivo]) == "demasiadas-paginas"
    assert aperturas == [False]


def test_el_tope_del_recorrido_es_lo_que_queda_tras_los_anteriores(
    tmp_path: Path, pdfs: Any
) -> None:
    dos = _escribir(tmp_path, pdfs.con_pikepdf(2), "dos.pdf")
    repetida = _escribir(tmp_path, _misma_pagina(pdfs, 2), "repetida.pdf")
    bomba = _escribir(tmp_path, _misma_pagina(pdfs, 50_000), "bomba.pdf")
    assert _codigo([dos, repetida]) == "demasiadas-paginas"
    assert _codigo([dos, bomba]) == "demasiadas-paginas"


# --- Privacidad de los errores --------------------------------------------------------------


@pytest.mark.parametrize("caso", [c for c in CASOS if ESPERADO[c] != "no-es-pdf"])
def test_el_error_no_lleva_causa_ni_el_mensaje_de_pikepdf(
    caso: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    pdfs: Any,
) -> None:
    archivo = _escribir(tmp_path, CASOS[caso](pdfs))
    with (
        caplog.at_level(logging.DEBUG),
        warnings.catch_warnings(record=True) as avisos,
        pytest.raises(ErrorHerramienta) as error,
    ):
        warnings.simplefilter("always")
        validar_entrada(_FICHA, [archivo])
    excepcion = error.value
    assert excepcion.__cause__ is None
    assert excepcion.__context__ is None
    assert str(excepcion) == MENSAJES[excepcion.codigo]
    traza = "".join(traceback.format_exception(excepcion))
    salida, errores = capfd.readouterr()
    for texto in (traza, caplog.text, salida, errores, *(str(a.message) for a in avisos)):
        assert NOMBRE not in texto
        assert str(tmp_path) not in texto
    assert avisos == []


def test_los_mensajes_de_qpdf_no_llegan_a_ningun_registro(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str], pdfs: Any
) -> None:
    # Un /Kids que apunta a un objeto que no existe: qpdf lo cuenta por el registro de pikepdf
    # («Pages tree includes non-dictionary object») y sigue, con cero páginas.
    archivo = _escribir(
        tmp_path,
        pdfs.a_mano(
            [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [9 0 R] /Count 1 >>",
            ]
        ),
    )
    with caplog.at_level(logging.DEBUG):
        assert _codigo([archivo]) == "sin-paginas"
    salida, errores = capfd.readouterr()
    assert caplog.records == []
    assert "Pages tree" not in salida + errores


def test_pikepdf_se_carga_antes_de_aislar_el_trabajo_y_sin_hilos() -> None:
    """El proceso del trabajo importa `trabajos.proceso` al arrancar (spawn): pikepdf y libqpdf
    quedan cargados antes de `aislar_proceso`, que exige un solo hilo."""
    codigo = (
        "import os, sys, threading\n"
        "import navaja_api.trabajos.proceso\n"
        "nativos = len(os.listdir('/proc/self/task')) if sys.platform == 'linux' else 1\n"
        "print('pikepdf' in sys.modules, threading.active_count(), nativos)\n"
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=60
    )
    # Tampoco hilos del sistema (los que arrancaría una biblioteca nativa al cargarse).
    assert salida.stdout.split() == ["True", "1", "1"]
