"""Fixtures comunes: PDF de prueba escritos a mano, carpeta del trabajo y programas externos."""

import io
import logging
import os
import random
import shutil
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pikepdf
import pytest

_OBJETOS = (
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
)


def _construir(relleno: int) -> bytes:
    """PDF mínimo de una página con `relleno` bytes de comentario tras la cabecera."""
    partes = bytearray(b"%PDF-1.4\n")
    if relleno == 1:
        partes += b"\n"
    elif relleno >= 2:
        # Se rellena al principio para que startxref siga cerca del final.
        partes += b"%" + b"x" * (relleno - 2) + b"\n"
    offsets = []
    for numero, objeto in enumerate(_OBJETOS, start=1):
        offsets.append(len(partes))
        partes += b"%d 0 obj\n%s\nendobj\n" % (numero, objeto)
    inicio_xref = len(partes)
    partes += b"xref\n0 %d\n0000000000 65535 f \n" % (len(_OBJETOS) + 1)
    for offset in offsets:
        partes += b"%010d 00000 n \n" % offset
    partes += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(_OBJETOS) + 1)
    partes += b"startxref\n%d\n%%%%EOF\n" % inicio_xref
    return bytes(partes)


def bytes_de_pdf(tamano: int | None = None) -> bytes:
    """Bytes de un PDF válido; con `tamano`, exactamente de ese tamaño."""
    minimo = _construir(0)
    if tamano is None:
        return minimo
    if tamano < len(minimo):
        raise ValueError(f"El PDF de prueba ocupa al menos {len(minimo)} bytes.")
    # El número de startxref puede ganar una cifra al rellenar: se ajusta a la baja.
    relleno = tamano - len(minimo)
    datos = _construir(relleno)
    while len(datos) > tamano:
        relleno -= 1
        datos = _construir(relleno)
    # Como mucho falta un byte: un salto de línea al final sigue siendo válido.
    return datos + b"\n" * (tamano - len(datos))


@pytest.fixture
def pdf_en_bytes() -> Callable[..., bytes]:
    """`bytes_de_pdf`: los bytes de un PDF válido de una página; con `tamano`, exactamente de
    ese tamaño. Para lo que escribe un Ghostscript simulado."""
    return bytes_de_pdf


def _con_pikepdf(
    paginas: int = 1,
    *,
    relleno: int = 0,
    titulo: str | None = None,
    ajustar: Callable[[pikepdf.Pdf], None] | None = None,
    **guardar: object,
) -> bytes:
    """Un PDF de `paginas` páginas en blanco generado con pikepdf.

    Con `relleno`, un flujo sin usar de ese tamaño (aleatorio: pikepdf comprime los flujos al
    guardar y unos ceros no pesarían nada); con `titulo`, el título de la información del
    documento; con `ajustar`, se aplica al PDF antes de guardarlo; `guardar` va a `save`.
    """
    salida = io.BytesIO()
    with pikepdf.new() as pdf:
        for _ in range(paginas):
            pdf.add_blank_page()
        if relleno:
            pdf.Root.Relleno = pdf.make_stream(random.Random(1).randbytes(relleno))
        if titulo is not None:
            pdf.docinfo.Title = titulo
        if ajustar is not None:
            ajustar(pdf)
        pdf.save(salida, **guardar)  # type: ignore[arg-type]
    return salida.getvalue()


def _a_mano(objetos: list[bytes], trailer: bytes = b"") -> bytes:
    """PDF con esos objetos (el 1 es el catálogo), su tabla de referencias y `trailer` dentro
    del diccionario del tráiler."""
    partes = bytearray(b"%PDF-1.4\n")
    offsets = []
    for numero, objeto in enumerate(objetos, start=1):
        offsets.append(len(partes))
        partes += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
    inicio = len(partes)
    partes += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    for offset in offsets:
        partes += b"%010d 00000 n \n" % offset
    partes += b"trailer\n<< /Size %d /Root 1 0 R " % (len(objetos) + 1) + trailer + b">>\n"
    partes += b"startxref\n%d\n%%%%EOF\n" % inicio
    return bytes(partes)


@dataclass(frozen=True)
class Pdfs:
    """Generadores de PDF de prueba: `con_pikepdf` (válidos, con opciones) y `a_mano` (con los
    objetos que se quiera, también rotos)."""

    con_pikepdf: Callable[..., bytes] = _con_pikepdf
    a_mano: Callable[..., bytes] = _a_mano


@pytest.fixture
def pdfs() -> Pdfs:
    """Los generadores de `Pdfs`. Los casos de prueba de cada módulo los reciben como
    argumento: los módulos de prueba no pueden importar este archivo."""
    return Pdfs()


@pytest.fixture
def pdf_de_prueba(tmp_path: Path) -> Callable[..., Path]:
    """Devuelve una función que escribe un PDF de prueba en `tmp_path/entrada`."""
    carpeta = tmp_path / "entrada"
    carpeta.mkdir()

    def crear(nombre: str = "prueba.pdf", tamano: int | None = None) -> Path:
        ruta = carpeta / nombre
        ruta.write_bytes(bytes_de_pdf(tamano))
        return ruta

    return crear


@pytest.fixture
def carpeta_trabajo(tmp_path: Path) -> Path:
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    return carpeta


@pytest.fixture(autouse=True)
def _sin_manejadores_de_trabajos() -> Iterator[None]:
    """El arranque de la app añade un manejador a `navaja.trabajos` que escribe en el
    `sys.stderr` de ese momento (la captura de pytest). Se quita al acabar cada prueba."""
    yield
    registro = logging.getLogger("navaja.trabajos")
    for manejador in list(registro.handlers):
        registro.removeHandler(manejador)


@pytest.fixture(autouse=True)
def herramienta_ejemplo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Publica la herramienta de ejemplo, apagada por defecto. Los procesos de los trabajos
    heredan el entorno al arrancar. Una prueba la apaga con `monkeypatch.delenv`."""
    monkeypatch.setenv("NAVAJA_HERRAMIENTA_EJEMPLO", "1")


def _exigir_programas(programas: Iterable[str]) -> None:
    """Se salta la prueba si falta alguno de los programas, salvo en la CI (variable `CI`
    definida, como en GitHub Actions), donde falla: allí deben estar instalados."""
    faltan = [programa for programa in programas if shutil.which(programa) is None]
    if not faltan:
        return
    if os.environ.get("CI"):
        pytest.fail(f"En la CI deben estar instalados: {', '.join(faltan)}")
    pytest.skip(f"No está instalado: {', '.join(faltan)}")


@pytest.fixture
def requerir_programas() -> Callable[[object], None]:
    """Devuelve una función que salta (o, en la CI, hace fallar) la prueba si falta algún
    programa de los que lanza la herramienta (`herramienta.programas`)."""

    def requerir(herramienta: object) -> None:
        _exigir_programas(getattr(herramienta, "programas", ()))

    return requerir


@pytest.fixture
def ghostscript() -> None:
    """Para las pruebas que lanzan Ghostscript de verdad."""
    _exigir_programas(["gs"])


# --- PDF escaneados y de referencia de `pdf-a-markdown` -------------------------------------------


@pytest.fixture(scope="session")
def motor_cargado() -> None:
    """Carga una vez el motor de `pdf-a-markdown` (PyMuPDF, PyMuPDF4LLM y el modelo de
    maquetación): la primera carga tarda, y así una alarma corta nunca corta una importación a
    medias. Los módulos que convierten de verdad lo piden con
    `pytestmark = pytest.mark.usefixtures("motor_cargado")`."""
    from navaja_api.herramientas.pdf_a_markdown import rapido

    rapido._cargar_motor()


class Escaneados:
    """Lo que comparten las pruebas de PDF escaneados y de referencia de `pdf-a-markdown`: hojas
    escaneadas y de texto con PyMuPDF, convertir, clasificar y leer el Markdown de un resultado.
    PyMuPDF y la herramienta se importan al usarlos, no al cargar este archivo."""

    @staticmethod
    def imagen(semilla: int = 0) -> Any:
        """Una «hoja escaneada» (`Pixmap`): fondo claro y líneas oscuras de largo distinto con
        cada semilla."""
        import pymupdf

        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 420), False)
        pix.set_rect(pix.irect, (235, 235, 230))
        for linea in range(12):
            largo = 120 + ((linea * 37 + semilla * 53) % 140)
            pix.set_rect(
                pymupdf.IRect(20, 30 + linea * 28, 20 + largo, 40 + linea * 28), (20, 20, 20)
            )
        return pix

    def hoja(self, documento: Any, semilla: int = 0) -> Any:
        """Añade a `documento` una página A4 que es esa imagen entera, sin texto."""
        pagina = documento.new_page(width=595, height=842)
        pagina.insert_image(pagina.rect, pixmap=self.imagen(semilla), keep_proportion=False)
        return pagina

    @staticmethod
    def hoja_de_texto(
        documento: Any, titulo: str = "Informe", palabra: str = "Zarzaparrilla"
    ) -> Any:
        """Añade a `documento` una página A4 con un título y un párrafo con `palabra`."""
        import pymupdf

        pagina = documento.new_page(width=595, height=842)
        pagina.insert_htmlbox(
            pymupdf.Rect(50, 50, 545, 480),
            f"<h1>{titulo}</h1><p>Un párrafo largo con la palabra {palabra} y varias más.</p>",
        )
        return pagina

    @staticmethod
    def clasificar(datos: bytes) -> tuple[int, int]:
        """`(con texto, escaneadas)` de un PDF, como las cuenta la herramienta."""
        import time

        import pymupdf

        from navaja_api.herramientas.pdf_a_markdown import rapido

        documento = pymupdf.open(stream=datos, filetype="pdf")
        try:
            return rapido._clasificar_paginas(documento, time.monotonic() + 60)
        finally:
            documento.close()

    @staticmethod
    def convertir(
        carpeta: Path, datos: bytes, opciones: Any = None, nombre: str = "entrada.pdf"
    ) -> Any:
        """Convierte el PDF con la herramienta, en `carpeta`: da el `Resultado` o lanza el error."""
        from navaja_api.herramientas.contrato import ejecutar_herramienta
        from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown

        entrada = carpeta / nombre
        entrada.write_bytes(datos)
        return ejecutar_herramienta(pdf_a_markdown, [entrada], carpeta, opciones or Opciones())

    @staticmethod
    def archivos(carpeta: Path) -> set[str]:
        """Los archivos de la carpeta, con rutas relativas y con `/`."""
        return {
            ruta.relative_to(carpeta).as_posix() for ruta in carpeta.rglob("*") if ruta.is_file()
        }

    @staticmethod
    def markdown(resultado: Any) -> str:
        """El Markdown de un resultado, sea el `.md` o el `documento.md` del `.zip`."""
        import zipfile

        if resultado.nombre_sugerido == "documento.md":
            return resultado.ruta.read_text(encoding="utf-8")
        with zipfile.ZipFile(resultado.ruta) as archivo:
            return archivo.read("documento.md").decode("utf-8")


@pytest.fixture
def escaneados() -> Escaneados:
    """Los ayudantes de `Escaneados`: los módulos de prueba no pueden importar este archivo."""
    return Escaneados()
