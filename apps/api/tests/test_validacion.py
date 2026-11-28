"""Validación común con pikepdf: PDF de verdad, páginas, cifrado y privacidad de los errores.

Los PDF se generan aquí con pikepdf (o a mano, los rotos), sin archivos de referencia.
"""

import io
import logging
import subprocess
import sys
import traceback
import warnings
from collections.abc import Callable
from pathlib import Path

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


def bytes_pdf(paginas: int, **guardar: object) -> bytes:
    """Un PDF de `paginas` páginas en blanco generado con pikepdf (`guardar` va a `save`)."""
    salida = io.BytesIO()
    with pikepdf.new() as pdf:
        for _ in range(paginas):
            pdf.add_blank_page()
        pdf.save(salida, **guardar)  # type: ignore[arg-type]
    return salida.getvalue()


def _pdf_a_mano(objetos: list[bytes]) -> bytes:
    """PDF con esos objetos (el 1 es el catálogo) y su tabla de referencias."""
    partes = bytearray(b"%PDF-1.4\n")
    offsets = []
    for numero, objeto in enumerate(objetos, start=1):
        offsets.append(len(partes))
        partes += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
    inicio = len(partes)
    partes += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    for offset in offsets:
        partes += b"%010d 00000 n \n" % offset
    partes += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objetos) + 1)
    partes += b"startxref\n%d\n%%%%EOF\n" % inicio
    return bytes(partes)


CASOS: dict[str, Callable[[], bytes]] = {
    "contrasena-de-apertura": lambda: bytes_pdf(
        2, encryption=pikepdf.Encryption(owner="propietaria", user="usuaria")
    ),
    "solo-propietario": lambda: bytes_pdf(
        2,
        encryption=pikepdf.Encryption(
            owner="propietaria", user="", allow=pikepdf.Permissions(extract=False)
        ),
    ),
    "aes-256-solo-propietario": lambda: bytes_pdf(
        1, encryption=pikepdf.Encryption(owner="propietaria", user="", aes=True, R=6)
    ),
    "cabecera-y-basura": lambda: b"%PDF-1.7\n" + bytes(range(256)) * 20,
    "solo-cabecera": lambda: b"%PDF-",
    "truncado": lambda: bytes_pdf(3)[:40],
    "sin-arbol-de-paginas": lambda: _pdf_a_mano([b"<< /Type /Catalog >>"]),
    "raiz-que-no-es-diccionario": lambda: _pdf_a_mano([b"[1 2 3]"]),
    "paginas-en-bucle": lambda: _pdf_a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>",
        ]
    ),
    "exe-renombrado": lambda: b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 200,
    "cero-paginas": lambda: bytes_pdf(0),
    "demasiadas-paginas": lambda: bytes_pdf(PAGINAS_MAXIMAS + 1),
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
def test_un_pdf_valido_hasta_el_limite_de_paginas_pasa(paginas: int, tmp_path: Path) -> None:
    validar_entrada(_FICHA, [_escribir(tmp_path, bytes_pdf(paginas))])


def test_una_pagina_mas_que_el_limite_es_demasiadas_paginas(tmp_path: Path) -> None:
    archivo = _escribir(tmp_path, bytes_pdf(PAGINAS_MAXIMAS + 1))
    assert _codigo([archivo]) == "demasiadas-paginas"


@pytest.mark.parametrize("caso", list(CASOS))
def test_cada_entrada_rara_da_su_codigo(caso: str, tmp_path: Path) -> None:
    assert _codigo([_escribir(tmp_path, CASOS[caso]())]) == ESPERADO[caso]


def test_las_paginas_se_suman_entre_todos_los_archivos(tmp_path: Path) -> None:
    dos = _escribir(tmp_path, bytes_pdf(2), "dos.pdf")
    uno = _escribir(tmp_path, bytes_pdf(1), "uno.pdf")
    validar_entrada(_FICHA, [dos, uno])
    assert _codigo([dos, dos]) == "demasiadas-paginas"


def test_sin_paginas_solo_si_ninguno_tiene(tmp_path: Path) -> None:
    vacio = _escribir(tmp_path, bytes_pdf(0), "vacio.pdf")
    uno = _escribir(tmp_path, bytes_pdf(1), "uno.pdf")
    validar_entrada(_FICHA, [vacio, uno])
    assert _codigo([vacio, vacio]) == "sin-paginas"


def test_un_pdf_que_qpdf_repara_con_avisos_vale(tmp_path: Path) -> None:
    # Cortado por la mitad, pikepdf aún encuentra las tres páginas reconstruyendo la tabla.
    datos = bytes_pdf(3)
    archivo = _escribir(tmp_path, datos[: len(datos) // 2])
    with abrir_pdf(archivo) as pdf:
        assert pdf.get_warnings()
        assert len(pdf.pages) == 3
    validar_entrada(_FICHA, [archivo])


def test_las_comprobaciones_baratas_van_antes_que_pikepdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    abiertos: list[Path] = []
    original = pikepdf.open

    def contar(ruta: Path, *args: object, **kwargs: object) -> pikepdf.Pdf:
        abiertos.append(ruta)
        return original(ruta, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(pikepdf, "open", contar)
    bueno = _escribir(tmp_path, bytes_pdf(1), "bueno.pdf")
    exe = _escribir(tmp_path, CASOS["exe-renombrado"](), "exe.pdf")
    # El segundo no es un PDF: no se llega a abrir ninguno.
    assert _codigo([bueno, exe]) == "no-es-pdf"
    assert abiertos == []


def test_el_pdf_se_cierra_tras_validarlo(tmp_path: Path) -> None:
    # En Windows, un archivo abierto no se puede borrar: si se borra, estaba cerrado.
    archivo = _escribir(tmp_path, bytes_pdf(1))
    validar_entrada(_FICHA, [archivo])
    archivo.unlink()
    protegido = _escribir(tmp_path, CASOS["solo-propietario"]())
    assert _codigo([protegido]) == "pdf-protegido"
    protegido.unlink()


# --- Privacidad de los errores --------------------------------------------------------------


@pytest.mark.parametrize("caso", [c for c in CASOS if ESPERADO[c] != "no-es-pdf"])
def test_el_error_no_lleva_causa_ni_el_mensaje_de_pikepdf(
    caso: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    archivo = _escribir(tmp_path, CASOS[caso]())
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
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    # Un /Kids que apunta a un objeto que no existe: qpdf lo cuenta por el registro de pikepdf
    # («Pages tree includes non-dictionary object») y sigue, con cero páginas.
    archivo = _escribir(
        tmp_path,
        _pdf_a_mano(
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
        "import sys, threading\n"
        "import navaja_api.trabajos.proceso\n"
        "print('pikepdf' in sys.modules, threading.active_count())\n"
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=60
    )
    assert salida.stdout.split() == ["True", "1"]
