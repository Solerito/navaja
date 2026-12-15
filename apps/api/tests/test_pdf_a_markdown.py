"""Herramienta `pdf-a-markdown` (modo Rápido): ficha, conversión, topes, PDF raros y de punta a
punta por la cola y por la API.

Los PDF con texto, tablas e imágenes se generan aquí con PyMuPDF. La conversión de verdad carga
el modelo de maquetación (onnxruntime) en el proceso de pruebas; las de punta a punta lo hacen
en el proceso aislado del trabajo, con Landlock, seccomp y los límites cuando corren en Linux.
"""

import asyncio
import io
import json
import math
import os
import random
import re
import signal
import struct
import subprocess
import sys
import textwrap
import time
import traceback
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pikepdf
import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from navaja_api.config import Config
from navaja_api.herramientas import plazo
from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, ejecutar_herramienta
from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown, rapido
from navaja_api.herramientas.registro import HERRAMIENTAS, obtener
from navaja_api.main import crear_app
from navaja_api.trabajos.cola import ColaEnMemoria
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.proceso import ejecutar_trabajo

NOMBRE = "informe-reservado-ñ-5521"
CONTENIDO = "Zarzaparrilla"
FIRMA_PNG = b"\x89PNG\r\n\x1a\n"
PDF = {"Content-Type": "application/pdf"}
# La carpeta de las imágenes lleva un id al azar en cada conversión (`imagenes-<id>`). `_zip` la
# cambia por esta para comparar los nombres y los enlaces.
CARPETA = "imagenes-xxxxxx"
CARPETA_IMAGENES = re.compile(r"imagenes-[a-z0-9]{6}")

HTML_ESTRUCTURA = f"""
<h1>Informe anual</h1>
<p>Primer párrafo del informe con la palabra {CONTENIDO}.</p>
<h2>Objetivos</h2>
<ul><li>Primer objetivo</li><li>Segundo objetivo</li><li>Tercer objetivo</li></ul>
<p>Fin del documento.</p>
"""


# --- PDF de prueba -------------------------------------------------------------------------------


def _pixmap(ancho: int = 240, alto: int = 180, rayas: bool = True) -> pymupdf.Pixmap:
    """Imagen RGB roja; con `rayas`, con rayas azules (no es de un solo color)."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, ancho, alto), False)
    pix.set_rect(pix.irect, (200, 30, 30))
    if rayas:
        for x in range(0, ancho, 12):
            pix.set_rect(pymupdf.IRect(x, 0, x + 6, alto), (30, 30, 200))
    return pix


def _pagina_con_texto(documento: pymupdf.Document, html: str) -> pymupdf.Page:
    pagina = documento.new_page()
    pagina.insert_htmlbox(pymupdf.Rect(50, 50, 545, 480), html)
    return pagina


def pdf_estructura() -> bytes:
    """Un título, un encabezado, una lista y una tabla con bordes, sin imágenes."""
    documento = pymupdf.open()
    pagina = _pagina_con_texto(documento, HTML_ESTRUCTURA)
    filas = [["Mes", "Ventas", "Gastos", "Saldo"]] + [
        [mes, str(100 * i), str(50 * i), str(50 * i)]
        for i, mes in enumerate(["Enero", "Febrero", "Marzo", "Abril", "Mayo"], 1)
    ]
    x0, y0, ancho, alto = 60, 520, 110, 22
    for i, fila in enumerate(filas):
        for j, celda in enumerate(fila):
            rect = pymupdf.Rect(
                x0 + j * ancho, y0 + i * alto, x0 + (j + 1) * ancho, y0 + (i + 1) * alto
            )
            pagina.draw_rect(rect, color=(0, 0, 0), width=0.8)
            pagina.insert_text((rect.x0 + 6, rect.y1 - 7), celda, fontsize=11)
    return documento.tobytes()


def pdf_con_imagenes(
    paginas: int = 1,
    *,
    distintas: bool = True,
    rect: tuple[float, float, float, float] = (100, 500, 400, 725),
    rayas: bool = True,
) -> bytes:
    """Texto y una imagen por página; con `distintas`, cada página con una imagen distinta."""
    documento = pymupdf.open()
    for numero in range(paginas):
        pagina = _pagina_con_texto(documento, f"<h1>Página {numero + 1}</h1><p>{CONTENIDO}</p>")
        pix = _pixmap(240 + (12 * numero if distintas else 0), 180, rayas)
        pagina.insert_image(pymupdf.Rect(*rect), pixmap=pix)
    return documento.tobytes()


def pdf_solo_texto(paginas: int = 1) -> bytes:
    documento = pymupdf.open()
    for numero in range(paginas):
        _pagina_con_texto(documento, f"<h1>Página {numero + 1}</h1><p>{CONTENIDO}</p>")
    return documento.tobytes()


def _escribir(carpeta: Path, datos: bytes, nombre: str = "entrada.pdf") -> Path:
    ruta = carpeta / nombre
    ruta.write_bytes(datos)
    return ruta


def _convertir(
    carpeta: Path, datos: bytes, nombre: str = "entrada.pdf", opciones: Opciones | None = None
) -> Resultado:
    entrada = _escribir(carpeta, datos, nombre)
    return ejecutar_herramienta(pdf_a_markdown, [entrada], carpeta, opciones or Opciones())


def _error(carpeta: Path, datos: bytes, nombre: str = "entrada.pdf") -> ErrorHerramienta:
    with pytest.raises(ErrorHerramienta) as error:
        _convertir(carpeta, datos, nombre)
    return error.value


def _archivos(carpeta: Path) -> set[str]:
    return {ruta.relative_to(carpeta).as_posix() for ruta in carpeta.rglob("*") if ruta.is_file()}


def _carpeta_del_zip(ruta: Path) -> str | None:
    """La carpeta de las imágenes del `.zip` (una sola, `imagenes-<id>`), o `None` si no hay."""
    with zipfile.ZipFile(ruta) as archivo:
        carpetas = {nombre.split("/")[0] for nombre in archivo.namelist() if "/" in nombre}
    assert len(carpetas) <= 1, carpetas
    if not carpetas:
        return None
    carpeta = carpetas.pop()
    assert CARPETA_IMAGENES.fullmatch(carpeta), carpeta
    return carpeta


def _zip(ruta: Path) -> dict[str, bytes]:
    """El contenido del `.zip`, con la carpeta de las imágenes cambiada por `CARPETA` en los
    nombres y en el `.md`."""
    carpeta = _carpeta_del_zip(ruta)
    with zipfile.ZipFile(ruta) as archivo:
        contenido = {nombre: archivo.read(nombre) for nombre in archivo.namelist()}
    if carpeta is None:
        return contenido
    return {
        nombre.replace(f"{carpeta}/", f"{CARPETA}/"): (
            datos.replace(f"{carpeta}/".encode(), f"{CARPETA}/".encode())
            if nombre == "documento.md"
            else datos
        )
        for nombre, datos in contenido.items()
    }


def _sin_rastro(error: ErrorHerramienta, *textos: str) -> None:
    assert error.__cause__ is None
    assert error.__context__ is None
    traza = "".join(traceback.format_exception(error))
    for texto in textos:
        assert texto not in str(error)
        assert texto not in traza


def _tamano_png(png: bytes) -> tuple[int, int]:
    assert png.startswith(FIRMA_PNG)
    return struct.unpack(">II", png[16:24])


@pytest.fixture(scope="module", autouse=True)
def _motor_cargado() -> None:
    """Carga el motor una vez antes de las pruebas: la primera carga del modelo tarda, y así
    una alarma corta nunca corta una importación a medias en el proceso de pruebas."""
    rapido._cargar_motor()


# --- Ficha y opciones ----------------------------------------------------------------------------


def test_esta_registrada_y_publicada() -> None:
    assert HERRAMIENTAS["pdf-a-markdown"] is pdf_a_markdown
    assert obtener("pdf-a-markdown") is pdf_a_markdown


def test_la_ficha_un_pdf_de_hasta_50_mib_y_150_paginas() -> None:
    ficha = pdf_a_markdown.ficha
    assert ficha.donde == "servidor"
    assert (ficha.entrada.minimo_archivos, ficha.entrada.maximo_archivos) == (1, 1)
    assert ficha.limites.tamano_maximo_bytes == 50 * 1024 * 1024
    assert ficha.limites.paginas_maximas == 150
    assert pdf_a_markdown.programas == ()


def test_declara_su_propio_tiempo_maximo_de_240_s() -> None:
    """Con un hilo, 150 páginas de texto denso pueden pasar de los 120 s del servidor."""
    assert pdf_a_markdown.ficha.limites.tiempo_maximo_s == 240
    assert HERRAMIENTAS["comprimir"].ficha.limites.tiempo_maximo_s is None


def test_las_opciones_por_defecto() -> None:
    assert Opciones().model_dump() == {"enlaces": "estandar", "imagenes": "incluir"}


@pytest.mark.parametrize(
    "opciones",
    [
        {"modo": "preciso"},
        {"enlaces": "wiki"},
        {"enlaces": "Obsidian"},
        {"enlaces": None},
        {"enlaces": 1},
        {"imagenes": "no"},
        {"imagenes": False},
        {"enlaces": "obsidian", "imagenes": "omitir", "extra": 1},
    ],
)
def test_opciones_raras_dan_opciones_no_validas(
    tmp_path: Path, opciones: dict[str, object]
) -> None:
    entrada = _escribir(tmp_path, pdf_solo_texto())
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(pdf_a_markdown, [entrada], tmp_path, opciones)
    assert error.value.codigo == "opciones-no-validas"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_las_opciones_son_inmutables() -> None:
    opciones = Opciones(enlaces="obsidian")
    with pytest.raises(ValidationError):
        opciones.enlaces = "estandar"  # type: ignore[misc]


def test_el_registro_y_la_api_no_cargan_el_motor() -> None:
    """Ni el proceso de la API ni lo que importa el proceso del trabajo antes de aislarse
    cargan PyMuPDF, onnxruntime o numpy: solo se importan dentro de `ejecutar`."""
    codigo = textwrap.dedent(
        """
        import sys
        import navaja_api.main, navaja_api.trabajos.proceso
        from navaja_api.herramientas.pdf_a_markdown import pdf_a_markdown, rapido
        pesados = ("pymupdf", "fitz", "pymupdf4llm", "onnxruntime", "numpy", "psutil")
        print(sorted(m for m in pesados if m in sys.modules))
        """
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=60
    )
    assert salida.stdout.strip() == "[]"


# --- Conversión ----------------------------------------------------------------------------------


def test_sin_imagenes_devuelve_un_md_con_titulos_listas_y_tabla(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_estructura())

    assert resultado.nombre_sugerido == "documento.md"
    assert resultado.tipo_mime == "text/markdown"
    assert resultado.aviso is None
    assert resultado.ruta == (tmp_path / "documento.md").resolve()
    assert _archivos(tmp_path) == {"entrada.pdf", "documento.md"}
    texto = resultado.ruta.read_text(encoding="utf-8")
    lineas = texto.splitlines()
    assert any(linea.startswith("# ") and "Informe anual" in linea for linea in lineas)
    assert any(linea.startswith("## ") and "Objetivos" in linea for linea in lineas)
    for objetivo in ("Primer objetivo", "Segundo objetivo", "Tercer objetivo"):
        assert f"- {objetivo}" in texto
    assert "|Mes|Ventas|Gastos|Saldo|" in texto
    assert "|---|---|---|---|" in texto
    assert "|Marzo|300|150|150|" in texto
    assert CONTENIDO in texto
    assert texto.endswith("\n") and not texto.endswith("\n\n")
    assert "\n\n\n" not in texto


def _foto(ancho: int = 300, alto: int = 225) -> pymupdf.Pixmap:
    """Una «foto»: degradados suaves con algo de ruido, que en PNG pesa mucho más que en JPEG."""
    azar = random.Random(1)
    muestras = bytearray()
    for y in range(alto):
        for x in range(ancho):
            for canal in range(3):
                valor = 128 + 60 * math.sin(x / 17 + canal) + 40 * math.cos(y / 11)
                muestras.append(max(0, min(255, int(valor + azar.gauss(0, 6)))))
    return pymupdf.Pixmap(pymupdf.csRGB, ancho, alto, bytes(muestras), False)


def _pintar_zona(pix: pymupdf.Pixmap) -> bytes | None:
    documento = pymupdf.open()
    pagina = documento.new_page()
    zona = pymupdf.Rect(50, 50, 350, 275)
    pagina.insert_image(zona, pixmap=pix)
    return rapido._pintar(pymupdf, pagina, zona)


def test_una_foto_se_guarda_en_jpeg_y_un_grafico_en_png() -> None:
    foto = _pintar_zona(_foto())
    assert foto is not None and foto.startswith(rapido._FIRMA_JPEG)
    grafico = _pintar_zona(_pixmap(300, 225, True))
    assert grafico is not None and grafico.startswith(FIRMA_PNG)


def test_la_extension_de_la_imagen_sale_de_su_formato(tmp_path: Path) -> None:
    imagenes = rapido._Imagenes(tmp_path / "parcial.zip", CARPETA)
    assert imagenes.anadir(rapido._FIRMA_JPEG + b" jpeg") == "imagenes-xxxxxx/imagen-001.jpg"
    assert imagenes.anadir(FIRMA_PNG + b" png") == "imagenes-xxxxxx/imagen-002.png"
    imagenes.cerrar()


def test_con_una_foto_el_zip_lleva_un_jpeg_enlazado(tmp_path: Path) -> None:
    documento = pymupdf.open()
    pagina = _pagina_con_texto(documento, f"<h1>Foto</h1><p>{CONTENIDO}</p>")
    pagina.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_foto())
    resultado = _convertir(tmp_path, documento.tobytes())

    contenido = _zip(resultado.ruta)
    assert set(contenido) == {"documento.md", "imagenes-xxxxxx/imagen-001.jpg"}
    assert contenido["imagenes-xxxxxx/imagen-001.jpg"].startswith(rapido._FIRMA_JPEG)
    assert "![](imagenes-xxxxxx/imagen-001.jpg)" in contenido["documento.md"].decode("utf-8")


def test_con_imagen_devuelve_un_zip_con_el_md_y_la_imagen(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_con_imagenes())

    assert resultado.nombre_sugerido == "documento.zip"
    assert resultado.tipo_mime == "application/zip"
    assert resultado.aviso is None
    assert _archivos(tmp_path) == {"entrada.pdf", "documento.zip"}
    contenido = _zip(resultado.ruta)
    assert set(contenido) == {"documento.md", "imagenes-xxxxxx/imagen-001.png"}
    texto = contenido["documento.md"].decode("utf-8")
    assert "![](imagenes-xxxxxx/imagen-001.png)" in texto
    assert CONTENIDO in texto
    ancho, alto = _tamano_png(contenido["imagenes-xxxxxx/imagen-001.png"])
    # 300 × 225 puntos a 150 ppp.
    assert (ancho, alto) == pytest.approx((625, 469), abs=2)


def test_el_zip_lleva_fecha_fija_y_nombres_propios(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_con_imagenes(2), nombre=f"{NOMBRE}.pdf")
    carpeta = _carpeta_del_zip(resultado.ruta)
    with zipfile.ZipFile(resultado.ruta) as archivo:
        entradas = archivo.infolist()
    assert [e.filename.replace(f"{carpeta}/", f"{CARPETA}/") for e in entradas] == [
        "imagenes-xxxxxx/imagen-001.png",
        "imagenes-xxxxxx/imagen-002.png",
        "documento.md",
    ]
    assert all(e.date_time == (1980, 1, 1, 0, 0, 0) for e in entradas)
    assert all(NOMBRE not in e.filename and "entrada" not in e.filename for e in entradas)


def test_una_imagen_repetida_se_guarda_una_vez(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_con_imagenes(3, distintas=False))
    contenido = _zip(resultado.ruta)
    assert set(contenido) == {"documento.md", "imagenes-xxxxxx/imagen-001.png"}
    assert (
        contenido["documento.md"].decode("utf-8").count("![](imagenes-xxxxxx/imagen-001.png)") == 3
    )


def test_una_imagen_diminuta_no_se_extrae(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_con_imagenes(rect=(100, 500, 115, 515)))
    assert resultado.nombre_sugerido == "documento.md"
    assert resultado.aviso is None
    assert "![](" not in resultado.ruta.read_text(encoding="utf-8")


def test_una_imagen_de_un_solo_color_no_se_extrae(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_con_imagenes(rayas=False))
    assert resultado.nombre_sugerido == "documento.md"
    assert resultado.aviso is None


def test_un_pdf_en_blanco_da_un_md_no_vacio(tmp_path: Path, pdfs: Any) -> None:
    resultado = _convertir(tmp_path, pdfs.con_pikepdf(2))
    assert resultado.nombre_sugerido == "documento.md"
    assert resultado.ruta.read_bytes() == b"\n"


def test_no_escribe_nada_en_la_salida(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """Ni MuPDF ni PyMuPDF4LLM ni onnxruntime escriben nada (llevarían trozos del contenido o
    la ruta), tampoco con un PDF que MuPDF tiene que reparar."""
    roto = pdf_solo_texto().replace(b"startxref", b"startxrof")
    capfd.readouterr()
    resultado = _convertir(tmp_path, roto, nombre=f"{NOMBRE}.pdf")
    assert CONTENIDO in resultado.ruta.read_text(encoding="utf-8")
    salida, errores = capfd.readouterr()
    assert (salida, errores) == ("", "")


# --- Opciones: enlaces de Obsidian, omitir las imágenes y la carpeta al azar ----------------------


def test_con_enlaces_de_obsidian_la_imagen_sale_como_enlace_de_obsidian(tmp_path: Path) -> None:
    resultado = _convertir(tmp_path, pdf_con_imagenes(2), opciones=Opciones(enlaces="obsidian"))
    contenido = _zip(resultado.ruta)
    assert set(contenido) == {
        "documento.md",
        f"{CARPETA}/imagen-001.png",
        f"{CARPETA}/imagen-002.png",
    }
    lineas = contenido["documento.md"].decode("utf-8").splitlines()
    assert f"![[{CARPETA}/imagen-001.png]]" in lineas
    assert f"![[{CARPETA}/imagen-002.png]]" in lineas
    assert not any(linea.startswith("![](") for linea in lineas)


def test_la_limpieza_con_enlaces_de_obsidian_solo_activa_los_propios() -> None:
    """Solo la línea de imagen que escribe PyMuPDF4LLM con una ruta propia sale como `![[...]]`;
    un `![[...]]` del texto del PDF, aunque apunte a la misma ruta, sale escapado."""
    ruta = "imagenes-abc123/imagen-001.png"
    texto = rapido._limpiar_markdown(
        f"![]({ruta})\n![[{ruta}]]\n![](imagenes-abc123/imagen-002.png)\nVer ![[nota]] aquí",
        {ruta},
        "obsidian",
    ).decode("utf-8")
    assert texto.splitlines() == [
        f"![[{ruta}]]",
        f"!\\[\\[{ruta}]]",
        "!\\[](imagenes-abc123/imagen-002.png)",
        "Ver !\\[\\[nota]] aquí",
    ]


def test_un_enlace_de_obsidian_escrito_en_el_pdf_sale_escapado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Con el id fijo, el PDF lleva exactamente la línea que escribe la herramienta.
    monkeypatch.setattr(rapido, "_nuevo_id", lambda: CARPETA.removeprefix("imagenes-"))
    documento = pymupdf.open()
    hoja = documento.new_page()
    hoja.insert_htmlbox(pymupdf.Rect(50, 50, 545, 120), f"<h1>Obsidian</h1><p>{CONTENIDO}</p>")
    hoja.insert_text((60, 200), "![[secreto.png]]", fontsize=11)
    hoja.insert_text((60, 220), f"![[{CARPETA}/imagen-001.png]]", fontsize=11)
    hoja.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_pixmap())
    resultado = _convertir(tmp_path, documento.tobytes(), opciones=Opciones(enlaces="obsidian"))
    assert _carpeta_del_zip(resultado.ruta) == CARPETA
    texto = _zip(resultado.ruta)["documento.md"].decode("utf-8")
    assert "\\[\\[secreto.png]]" in texto
    assert "![[secreto.png]]" not in texto
    # La misma línea que escribe la herramienta, venida del PDF, sale escapada.
    assert f"!\\[\\[{CARPETA}/imagen-001.png]]" in texto
    # Solo la línea que escribe la herramienta queda activa.
    assert texto.count("![[") == 1
    assert f"![[{CARPETA}/imagen-001.png]]" in texto.splitlines()
    _sin_marcado_activo(texto, frozenset({f"![[{CARPETA}/imagen-001.png]]"}))


@pytest.mark.parametrize("enlaces", ["estandar", "obsidian"])
def test_omitir_las_imagenes_da_un_md_sin_imagenes_ni_aviso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enlaces: str
) -> None:
    llamadas = _contar_pintadas(monkeypatch)
    resultado = _convertir(
        tmp_path,
        pdf_con_imagenes(2),
        opciones=Opciones.model_validate({"enlaces": enlaces, "imagenes": "omitir"}),
    )
    assert (resultado.nombre_sugerido, resultado.tipo_mime) == ("documento.md", "text/markdown")
    assert resultado.aviso is None
    assert llamadas == []
    assert _archivos(tmp_path) == {"entrada.pdf", "documento.md"}
    texto = resultado.ruta.read_text(encoding="utf-8")
    assert CONTENIDO in texto
    assert "![" not in texto
    assert "imagenes-" not in texto


def test_omitir_las_imagenes_tampoco_avisa_con_el_tope_lleno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 0)
    resultado = _convertir(tmp_path, pdf_con_imagenes(), opciones=Opciones(imagenes="omitir"))
    assert (resultado.nombre_sugerido, resultado.aviso) == ("documento.md", None)


def test_la_carpeta_de_imagenes_lleva_un_id_al_azar() -> None:
    carpetas = {rapido.carpeta_de_imagenes() for _ in range(50)}
    assert all(CARPETA_IMAGENES.fullmatch(carpeta) for carpeta in carpetas)
    assert len(carpetas) == 50


def test_dos_conversiones_del_mismo_pdf_usan_carpetas_distintas(tmp_path: Path) -> None:
    datos = pdf_con_imagenes()
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    primera = _carpeta_del_zip(_convertir(tmp_path / "a", datos).ruta)
    segunda = _carpeta_del_zip(_convertir(tmp_path / "b", datos).ruta)
    assert primera is not None and segunda is not None
    assert primera != segunda
    with zipfile.ZipFile(tmp_path / "b" / "documento.zip") as archivo:
        assert f"![]({segunda}/imagen-001.png)" in archivo.read("documento.md").decode("utf-8")


def test_el_id_de_la_carpeta_sale_de_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    elegidos: list[str] = []

    def elegir(alfabeto: str) -> str:
        elegidos.append(alfabeto)
        return "q"

    monkeypatch.setattr(rapido.secrets, "choice", elegir)
    assert rapido.carpeta_de_imagenes() == "imagenes-qqqqqq"
    assert elegidos == ["abcdefghijklmnopqrstuvwxyz0123456789"] * 6


# --- Topes ---------------------------------------------------------------------------------------


def test_tope_de_imagenes_deja_fuera_las_demas_y_avisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 1)
    resultado = _convertir(tmp_path, pdf_con_imagenes(2))
    assert resultado.aviso == "imagenes-omitidas"
    contenido = _zip(resultado.ruta)
    assert set(contenido) == {"documento.md", "imagenes-xxxxxx/imagen-001.png"}
    assert contenido["documento.md"].decode("utf-8").count("![](") == 1


def test_tope_de_bytes_de_imagenes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_BYTES_IMAGENES", 100)
    resultado = _convertir(tmp_path, pdf_con_imagenes())
    assert (resultado.nombre_sugerido, resultado.aviso) == ("documento.md", "imagenes-omitidas")
    assert "![](" not in resultado.ruta.read_text(encoding="utf-8")
    assert _archivos(tmp_path) == {"entrada.pdf", "documento.md"}


def test_una_imagen_grande_se_pinta_a_menos_resolucion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_PIXELES_IMAGEN", 40_000)
    resultado = _convertir(tmp_path, pdf_con_imagenes())
    ancho, alto = _tamano_png(_zip(resultado.ruta)["imagenes-xxxxxx/imagen-001.png"])
    assert ancho * alto <= 40_000 * 1.02
    assert ancho > alto > 100


def test_una_imagen_que_no_se_puede_pintar_se_deja_fuera(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Por ejemplo, una bomba de descompresión que no cabe en la memoria del trabajo."""

    def sin_memoria(*_argumentos: object) -> bytes:
        raise MemoryError

    monkeypatch.setattr(rapido, "_pintar", sin_memoria)
    resultado = _convertir(tmp_path, pdf_con_imagenes())
    assert (resultado.nombre_sugerido, resultado.aviso) == ("documento.md", "imagenes-omitidas")


def test_markdown_demasiado_grande(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_BYTES_MARKDOWN", 10)
    assert _error(tmp_path, pdf_solo_texto()).codigo == "desconocido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_zip_demasiado_grande_no_deja_nada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_BYTES_RESULTADO", 1000)
    assert _error(tmp_path, pdf_con_imagenes()).codigo == "desconocido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_pagina_enorme(tmp_path: Path) -> None:
    documento = pymupdf.open()
    documento.new_page(width=14400, height=14400)
    assert _error(tmp_path, documento.tobytes()).codigo == "desconocido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


# --- Tiempo --------------------------------------------------------------------------------------


def test_sin_tiempo_no_empieza(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plazo, "tiempo_restante", lambda: 0.0)
    assert _error(tmp_path, pdf_solo_texto()).codigo == "tiempo-agotado"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_si_se_acaba_el_tiempo_a_medias_borra_el_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se acaba tras guardar la primera imagen: el `.zip` a medias no se queda."""
    anadir = rapido._Imagenes.anadir
    comprobar = rapido._comprobar_reloj
    guardadas: list[str] = []

    def anadir_y_apuntar(self: rapido._Imagenes, png: bytes, clave: object = None) -> str | None:
        ruta = anadir(self, png, clave)
        guardadas.append(str(ruta))
        return ruta

    def reloj(fin: float) -> None:
        if guardadas:
            raise rapido._TiempoAgotado
        comprobar(fin)

    monkeypatch.setattr(rapido._Imagenes, "anadir", anadir_y_apuntar)
    monkeypatch.setattr(rapido, "_comprobar_reloj", reloj)
    assert _error(tmp_path, pdf_con_imagenes(2)).codigo == "tiempo-agotado"
    assert guardadas
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_el_plazo_deja_margen_antes_del_tiempo_del_trabajo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(plazo, "tiempo_restante", lambda: 120.0)
    assert rapido._plazo_s() == 120.0 - rapido.MARGEN_TIEMPO_S
    monkeypatch.setattr(plazo, "tiempo_restante", lambda: 8.0)
    assert rapido._plazo_s() == 4.0


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="Solo en POSIX")
def test_la_alarma_corta_a_medias_y_se_retira() -> None:
    anterior = signal.getsignal(signal.SIGALRM)
    with rapido._alarma(30):
        # Vuelve a sonar cada segundo si la primera se pierde.
        assert signal.getitimer(signal.ITIMER_REAL)[1] == pytest.approx(1.0)
    with pytest.raises(rapido._TiempoAgotado), rapido._alarma(0.05):
        time.sleep(2)
    assert signal.getsignal(signal.SIGALRM) == anterior
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="Solo en POSIX")
def test_la_alarma_corta_la_conversion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rapido, "_plazo_s", lambda: 0.05)
    monkeypatch.setattr(rapido, "_comprobar_reloj", lambda _fin: None)
    assert _error(tmp_path, pdf_con_imagenes(20)).codigo == "tiempo-agotado"
    assert _archivos(tmp_path) == {"entrada.pdf"}


# --- PDF raros -----------------------------------------------------------------------------------


def test_un_pdf_protegido_lo_rechaza_la_validacion_comun(tmp_path: Path, pdfs: Any) -> None:
    datos = pdfs.con_pikepdf(encryption=pikepdf.Encryption(owner="x", user=""))
    assert _error(tmp_path, datos).codigo == "pdf-protegido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_si_mupdf_ve_mas_paginas_que_el_limite(tmp_path: Path) -> None:
    entrada = _escribir(tmp_path, pdf_solo_texto(3))
    with pytest.raises(ErrorHerramienta) as error:
        rapido.convertir(entrada, tmp_path, paginas_maximas=2)
    assert error.value.codigo == "demasiadas-paginas"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_si_mupdf_no_lo_puede_abrir_pdf_danado_sin_la_ruta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pymupdf as modulo

    def abrir(ruta: str, **_opciones: object) -> object:
        raise RuntimeError(f"no se puede abrir {ruta}")

    entrada = _escribir(tmp_path, pdf_solo_texto(), f"{NOMBRE}.pdf")
    monkeypatch.setattr(modulo, "open", abrir)
    with pytest.raises(ErrorHerramienta) as error:
        rapido.convertir(entrada, tmp_path, paginas_maximas=300)
    assert error.value.codigo == "pdf-danado"
    _sin_rastro(error.value, NOMBRE, str(tmp_path))


def test_un_fallo_inesperado_no_arrastra_la_ruta_ni_el_contenido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fallar(*_argumentos: object, **_opciones: object) -> object:
        raise ValueError(f"{tmp_path} {CONTENIDO}")

    monkeypatch.setattr(rapido, "_extraer_imagenes", fallar)
    error = _error(tmp_path, pdf_con_imagenes(), f"{NOMBRE}.pdf")
    assert error.codigo == "desconocido"
    _sin_rastro(error, NOMBRE, CONTENIDO, str(tmp_path))
    assert _archivos(tmp_path) == {f"{NOMBRE}.pdf"}


def test_un_pdf_que_mupdf_repara_a_cero_paginas(tmp_path: Path, pdfs: Any) -> None:
    """Pasa la validación con qpdf pero MuPDF no ve ninguna página: no sale un resultado vacío."""
    datos = pdfs.a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 0 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
        ]
    )
    try:
        resultado = _convertir(tmp_path, datos)
    except ErrorHerramienta as error:
        assert error.codigo in ("sin-paginas", "pdf-danado")
        assert _archivos(tmp_path) == {"entrada.pdf"}
    else:
        assert resultado.ruta.stat().st_size > 0


# --- De punta a punta ----------------------------------------------------------------------------


def _por_la_cola(carpeta: Path, datos: bytes, opciones: dict[str, object] | None = None) -> Trabajo:
    """Un trabajo por la cola de verdad, en su proceso aislado (en Linux, con Landlock, seccomp
    y el límite de memoria por defecto)."""
    carpeta.mkdir()
    entrada = _escribir(carpeta, datos)
    trabajo = Trabajo(
        id="t1",
        carpeta=carpeta,
        funcion=ejecutar_trabajo,
        argumentos=("pdf-a-markdown", (str(entrada),), str(carpeta), opciones or {}),
        creado=time.monotonic(),
        # Como lo pone el gestor: el de la ficha, que manda sobre el de la cola.
        tiempo_maximo_s=pdf_a_markdown.ficha.limites.tiempo_maximo_s,
    )

    async def escenario() -> None:
        cola = ColaEnMemoria(
            simultaneos=1, capacidad=1, tiempo_maximo_s=110, al_terminar=lambda _: None
        )
        await cola.iniciar()
        try:
            cola.encolar(trabajo)
            limite = time.monotonic() + 120
            while trabajo.estado not in ("terminado", "error"):
                assert time.monotonic() < limite
                await asyncio.sleep(0.05)
        finally:
            await cola.detener()

    asyncio.run(escenario())
    return trabajo


def test_por_la_cola_con_imagenes_da_un_zip(tmp_path: Path) -> None:
    trabajo = _por_la_cola(tmp_path / "trabajo", pdf_con_imagenes(2))
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    assert trabajo.resultado.nombre_sugerido == "documento.zip"
    # Nada más en la carpeta: ni la telemetría de onnxruntime ni nada de otra biblioteca.
    assert _archivos(tmp_path / "trabajo") == {"entrada.pdf", "documento.zip"}
    assert [p.name for p in (tmp_path / "trabajo").iterdir() if p.is_dir()] == []
    assert trabajo.resultado.aviso is None
    contenido = _zip(trabajo.resultado.ruta)
    assert set(contenido) == {
        "documento.md",
        "imagenes-xxxxxx/imagen-001.png",
        "imagenes-xxxxxx/imagen-002.png",
    }
    texto = contenido["documento.md"].decode("utf-8")
    assert "![](imagenes-xxxxxx/imagen-002.png)" in texto
    assert CONTENIDO in texto


def test_por_la_cola_con_enlaces_de_obsidian(tmp_path: Path) -> None:
    """La carpeta al azar (`secrets`, que en Linux usa `getrandom`) también se elige dentro del
    proceso aislado, con el filtro de seccomp puesto."""
    trabajo = _por_la_cola(tmp_path / "trabajo", pdf_con_imagenes(), {"enlaces": "obsidian"})
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    contenido = _zip(trabajo.resultado.ruta)
    assert set(contenido) == {"documento.md", f"{CARPETA}/imagen-001.png"}
    assert f"![[{CARPETA}/imagen-001.png]]" in contenido["documento.md"].decode("utf-8")


def test_por_la_cola_omitir_las_imagenes_da_un_md(tmp_path: Path) -> None:
    trabajo = _por_la_cola(tmp_path / "trabajo", pdf_con_imagenes(), {"imagenes": "omitir"})
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    assert (trabajo.resultado.nombre_sugerido, trabajo.resultado.aviso) == ("documento.md", None)
    assert _archivos(tmp_path / "trabajo") == {"entrada.pdf", "documento.md"}


def test_por_la_cola_una_foto_sale_en_jpeg(tmp_path: Path) -> None:
    """El JPEG también se codifica dentro del proceso aislado (Landlock, seccomp y topes)."""
    documento = pymupdf.open()
    pagina = _pagina_con_texto(documento, f"<h1>Foto</h1><p>{CONTENIDO}</p>")
    pagina.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_foto())
    trabajo = _por_la_cola(tmp_path / "trabajo", documento.tobytes())
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    assert _archivos(tmp_path / "trabajo") == {"entrada.pdf", "documento.zip"}
    contenido = _zip(trabajo.resultado.ruta)
    assert set(contenido) == {"documento.md", "imagenes-xxxxxx/imagen-001.jpg"}
    assert "![](imagenes-xxxxxx/imagen-001.jpg)" in contenido["documento.md"].decode("utf-8")


def test_por_la_cola_sin_imagenes_da_un_md(tmp_path: Path) -> None:
    trabajo = _por_la_cola(tmp_path / "trabajo", pdf_estructura())
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    assert trabajo.resultado.tipo_mime == "text/markdown"
    texto = trabajo.resultado.ruta.read_text(encoding="utf-8")
    assert "|Mes|Ventas|Gastos|Saldo|" in texto
    assert "- Primer objetivo" in texto


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, object]:
    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


@pytest.mark.parametrize(
    ("datos", "nombre", "tipo"),
    [
        (pdf_con_imagenes(), "documento.zip", "application/zip"),
        (pdf_estructura(), "documento.md", "text/markdown"),
    ],
    ids=["zip", "md"],
)
def test_por_la_api_de_punta_a_punta(tmp_path: Path, datos: bytes, nombre: str, tipo: str) -> None:
    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base"))) as cliente:
        respuesta = cliente.post(
            "/api/trabajos", params={"herramienta": "pdf-a-markdown"}, content=datos, headers=PDF
        )
        assert respuesta.status_code == 202
        id_trabajo = respuesta.json()["id"]
        # El gestor pasa a la cola el tiempo de la ficha.
        trabajo = cliente.app.state.trabajos.obtener(id_trabajo)  # type: ignore[attr-defined]
        assert trabajo.tiempo_maximo_s == 240
        estado = _esperar_fin(cliente, id_trabajo)
        assert estado["estado"] == "terminado", estado
        assert estado["aviso"] is None
        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert descarga.status_code == 200
    assert descarga.headers["content-type"].split(";")[0] == tipo
    assert f'filename="{nombre}"' in descarga.headers["content-disposition"]
    if tipo == "application/zip":
        with zipfile.ZipFile(io.BytesIO(descarga.content)) as archivo:
            assert "documento.md" in archivo.namelist()
    else:
        assert "Informe anual" in descarga.content.decode("utf-8")


@pytest.mark.skipif(sys.platform != "linux", reason="Lee /proc/self (solo Linux)")
def test_la_conversion_cabe_en_la_memoria_del_trabajo_y_no_deja_hilos(tmp_path: Path) -> None:
    """En un proceso nuevo, sin aislar (para poder leer /proc/self): la memoria virtual máxima
    de una conversión con texto, tabla e imágenes deja margen bajo el límite del trabajo
    (`NAVAJA_MEMORIA_TRABAJO_MB`, 768 MiB por defecto) y no queda ningún hilo más que el
    principal (onnxruntime, OpenMP y OpenBLAS con uno)."""
    documento = pymupdf.open(stream=pdf_con_imagenes(8), filetype="pdf")
    documento.insert_pdf(pymupdf.open(stream=pdf_estructura(), filetype="pdf"))
    entrada = _escribir(tmp_path, documento.tobytes())
    codigo = textwrap.dedent(
        """
        import json, os, sys, threading
        from pathlib import Path
        from navaja_api.herramientas.pdf_a_markdown import rapido
        carpeta = Path(sys.argv[2])
        resultado = rapido.convertir(Path(sys.argv[1]), carpeta, paginas_maximas=300)
        estado = dict(
            linea.split(":", 1) for linea in open("/proc/self/status") if ":" in linea
        )
        print(json.dumps({
            "pico_kib": int(estado["VmPeak"].split()[0]),
            "hilos": len(os.listdir("/proc/self/task")),
            "hilos_python": threading.active_count(),
            "nombre": resultado.nombre_sugerido,
        }))
        """
    )
    entorno = {clave: valor for clave, valor in os.environ.items() if "THREADS" not in clave}
    salida = subprocess.run(
        [sys.executable, "-c", codigo, str(entrada), str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        env=entorno,
    )
    datos = json.loads(salida.stdout.strip().splitlines()[-1])
    assert datos["nombre"] == "documento.zip"
    assert (datos["hilos"], datos["hilos_python"]) == (1, 1), datos
    pico_mib = datos["pico_kib"] / 1024
    assert pico_mib < 0.85 * Config(carpeta_trabajos=tmp_path).memoria_trabajo_bytes / 2**20, (
        f"Memoria virtual máxima: {pico_mib:.0f} MiB"
    )


# --- Cabeceras, páginas giradas y marcado --------------------------------------------------------


def _caja(clase: str, texto: str) -> SimpleNamespace:
    return SimpleNamespace(boxclass=clase, textlines=[{"spans": [{"text": texto}]}])


def test_las_cabeceras_y_pies_repetidos_solo_salen_la_primera_vez() -> None:
    paginas = [
        SimpleNamespace(
            boxes=[
                _caja("page-header", f"Empresa  Ejemplo — página {numero}"),
                _caja("text", f"Cuerpo {numero}"),
                _caja("page-footer", f"{numero} de 3"),
                _caja("page-footer", "Solo en la tercera" if numero == 3 else ""),
            ]
        )
        for numero in (1, 2, 3)
    ]
    rapido._quitar_cabeceras_repetidas(SimpleNamespace(pages=paginas))
    textos = [[rapido._texto_de_caja(c) for c in pagina.boxes] for pagina in paginas]
    assert textos[0] == ["Empresa  Ejemplo — página 1", "Cuerpo 1", "1 de 3", ""]
    assert textos[1] == ["Cuerpo 2", ""]
    assert textos[2] == ["Cuerpo 3", "Solo en la tercera"]


def test_una_pagina_con_el_texto_escrito_para_su_giro_tambien_se_lee(tmp_path: Path) -> None:
    """Texto escrito en vertical en una página con `/Rotate` 90 (una tabla apaisada): se ve
    horizontal y se lee."""
    documento = pymupdf.open()
    hoja = documento.new_page()
    for numero in range(6):
        hoja.insert_text(
            (100 + 20 * numero, 700), f"{CONTENIDO} apaisada {numero}", fontsize=11, rotate=90
        )
    hoja.set_rotation(90)
    texto = _convertir(tmp_path, documento.tobytes()).ruta.read_text(encoding="utf-8")
    assert f"{CONTENIDO} apaisada 0" in texto


PELIGROSAS = [
    "<img src=https://ejemplo.invalid/espia.png>",
    "<script>alert(1)</script>",
    "<iframe src=https://ejemplo.invalid></iframe>",
    "[pulsa](javascript:alert(1))",
    "![](https://ejemplo.invalid/espia.png)",
    "![[../secreto.png]]",
    "<https://ejemplo.invalid>",
    "\\<b onmouseover=alert(1)>x</b>",
    "\\[x](javascript:alert(1))",
    "[x][r]",
    "[r]: javascript:alert(1)",
    "![](imagenes-xxxxxx/imagen-001.png)",
]


def _sin_marcado_activo(texto: str, propias: frozenset[str] = frozenset()) -> None:
    """Sin `<` salvo las etiquetas permitidas y con todo `[` escapado (precedido de un número
    impar de barras), salvo en las líneas de imagen propias."""
    for linea in texto.splitlines():
        if linea in propias:
            continue
        assert "<" not in rapido._ETIQUETA_PERMITIDA.sub("", linea), linea
        for corchete in re.finditer(r"\[", linea):
            antes = linea[: corchete.start()]
            barras = len(antes) - len(antes.rstrip("\\"))
            assert barras % 2 == 1, linea


@pytest.mark.parametrize("cadena", PELIGROSAS)
def test_la_limpieza_neutraliza_el_marcado_del_pdf(cadena: str) -> None:
    texto = rapido._limpiar_markdown(f"Antes {cadena} después\n{cadena}\n").decode("utf-8")
    _sin_marcado_activo(texto)


@pytest.mark.parametrize("inicio", ["---", "\n\n---  ", "-----"])
def test_un_guion_triple_al_principio_no_abre_propiedades(inicio: str) -> None:
    texto = rapido._limpiar_markdown(f"{inicio}\ntitle: x\n---\nCuerpo\n").decode("utf-8")
    assert texto.startswith(r"\---")
    assert "\n---\n" in texto  # Más abajo, una línea horizontal sigue siendo lo que era.


def test_una_lista_al_principio_no_se_toca() -> None:
    assert rapido._limpiar_markdown("- uno\n- dos\n") == b"- uno\n- dos\n"


def test_la_limpieza_respeta_el_markdown_que_genera_pymupdf4llm() -> None:
    barra = rapido._BARRA_EN_CELDA
    generado = (
        "# **Título**\n\n## Sección\n\n- Primer punto\n\n**negrita** _cursiva_ ~~tachado~~\n\n"
        f"|Mes|Nota{barra}extra|\n|---|---|\n|Enero|uno<br>dos|\n\n"
        "x<sup>2</sup> <u>sub</u> <mark>marca</mark>\n\n> Nota al pie\n\n"
        "<!-- Start of picture text -->\nuna<br>texto<br><!-- End of picture text -->\n\n"
        "![](imagenes-xxxxxx/imagen-001.png)\n"
    )
    texto = rapido._limpiar_markdown(generado, {"imagenes-xxxxxx/imagen-001.png"}).decode("utf-8")
    for esperado in (
        "# **Título**",
        "## Sección",
        "- Primer punto",
        "**negrita** _cursiva_ ~~tachado~~",
        "|Mes|Nota\\|extra|",
        "|---|---|",
        "|Enero|uno<br>dos|",
        "x<sup>2</sup> <u>sub</u> <mark>marca</mark>",
        "> Nota al pie",
        "una<br>texto",
        "![](imagenes-xxxxxx/imagen-001.png)",
    ):
        assert esperado in texto.splitlines(), (esperado, texto)
    assert "<!--" not in texto
    assert "picture text" not in texto
    _sin_marcado_activo(texto, frozenset({"![](imagenes-xxxxxx/imagen-001.png)"}))


@pytest.mark.parametrize(
    "linea",
    [
        "texto <!-- End of picture text -->",
        "<!-- Start of picture text -->texto",
        "a<br><!-- END OF PICTURE TEXT --> b",
    ],
)
def test_las_marcas_de_texto_en_imagen_se_quitan_en_cualquier_sitio(linea: str) -> None:
    texto = rapido._limpiar_markdown(linea).decode("utf-8")
    assert "picture text" not in texto.lower()
    assert "&lt;" not in texto


# --- Código ---------------------------------------------------------------------------------------


def _bloque(*lineas: str) -> str:
    return "\n".join([rapido._BLOQUE, *lineas, rapido._FIN_BLOQUE])


def _en_linea(contenido: str) -> str:
    return f"{rapido._CODIGO}{contenido}{rapido._FIN_CODIGO}"


@pytest.mark.parametrize(
    "linea",
    [
        "```dataviewjs",
        "   ```dataview",
        "~~~dataviewjs",
        "  ~~~",
        "`$= dv.pages().length`",
        "`= this.file.name`",
        "texto con `código` falso",
    ],
)
def test_los_acentos_y_las_vallas_del_pdf_no_quedan_activos(linea: str) -> None:
    texto = rapido._limpiar_markdown(f"{linea}\ncontenido\n```").decode("utf-8")
    for salida in texto.splitlines():
        # Ningún acento sin escapar y ninguna línea que abra un bloque.
        for acento in re.finditer("`", salida):
            antes = salida[: acento.start()]
            assert (len(antes) - len(antes.rstrip("\\"))) % 2 == 1, salida
        assert not re.match(r" {0,3}(```|~~~)", salida), salida


def test_un_bloque_de_codigo_sale_tal_cual_entre_vallas_que_no_se_pueden_cerrar() -> None:
    contenido = ["if a < b and c[0]:", "    print('<script>')", "````", "fin \\ de"]
    texto = rapido._limpiar_markdown(f"Antes\n\n{_bloque(*contenido)}\n\nDespués").decode("utf-8")
    lineas = texto.splitlines()
    inicio = lineas.index("`````")
    assert lineas[inicio + 1 : inicio + 1 + len(contenido)] == contenido
    assert lineas[inicio + 1 + len(contenido)] == "`````"
    assert lineas[0] == "Antes" and lineas[-1] == "Después"


def test_un_bloque_conserva_sus_lineas_en_blanco() -> None:
    texto = rapido._limpiar_markdown(_bloque("a", "", "", "", "b")).decode("utf-8")
    assert texto == "```\na\n\n\n\nb\n```\n"


def test_el_codigo_en_linea_sale_tal_cual_con_delimitadores_mas_largos() -> None:
    texto = rapido._limpiar_markdown(
        f"Usa {_en_linea('a < b[0]')} y {_en_linea('x `y` z')} o {_en_linea('`')}."
    ).decode("utf-8")
    assert texto == "Usa `a < b[0]` y ``x `y` z`` o `` ` ``.\n"


@pytest.mark.parametrize("consulta", ["= this.file.name", "$= dv.pages().length", "  $=x"])
def test_una_consulta_de_dataview_en_codigo_en_linea_sale_como_texto(consulta: str) -> None:
    texto = rapido._limpiar_markdown(f"Antes {_en_linea(consulta)} después").decode("utf-8")
    assert "`" not in texto.replace("\\`", "")
    assert consulta.strip() in texto


def test_las_marcas_que_vienen_del_pdf_se_quitan(tmp_path: Path) -> None:
    """Un PDF que produce los no-caracteres de las marcas (por su tabla ToUnicode) no puede
    abrir un bloque ni un código en línea: se quitan de su texto antes de generar."""
    documento = pymupdf.open()
    hoja = documento.new_page()
    hoja.insert_htmlbox(pymupdf.Rect(50, 50, 545, 300), f"<p>{CONTENIDO}</p>")
    marcas = "".join(rapido._MARCAS)
    hoja.insert_text((60, 400), f"x{marcas}<script>y", fontsize=11)
    texto = _convertir(tmp_path, documento.tobytes()).ruta.read_text(encoding="utf-8")
    assert not any(marca in texto for marca in rapido._MARCAS)
    assert "<script>" not in texto


def test_el_texto_monoespaciado_sale_como_codigo_sin_escapar(tmp_path: Path) -> None:
    documento = pymupdf.open()
    hoja = documento.new_page()
    hoja.insert_htmlbox(
        pymupdf.Rect(50, 50, 545, 500),
        f"<h1>Código</h1><p>{CONTENIDO}: usa <code>a &lt; b[0]</code> en la llamada.</p>"
        "<pre>if a &lt; b:\n    c[0] = 1</pre>",
    )
    texto = _convertir(tmp_path, documento.tobytes()).ruta.read_text(encoding="utf-8")
    assert CONTENIDO in texto
    assert "&lt;" not in texto
    assert "\\[" not in texto
    _sin_marcado_activo_fuera_de_codigo(texto)


def _sin_marcado_activo_fuera_de_codigo(texto: str) -> None:
    """Fuera de los bloques y del código en línea, ningún `<` ni `[` activo."""
    sin_bloques = re.sub(r"(?ms)^(`{3,})\n.*?^\1$", "", texto)
    sin_codigo = re.sub(r"(`+).+?\1", "", sin_bloques)
    _sin_marcado_activo(sin_codigo)


def test_una_linea_de_imagen_que_no_es_nuestra_se_neutraliza() -> None:
    texto = rapido._limpiar_markdown(
        "![](imagenes-xxxxxx/imagen-001.png)\n![](imagenes-xxxxxx/imagen-002.png)",
        {"imagenes-xxxxxx/imagen-001.png"},
    ).decode("utf-8")
    assert texto.splitlines() == [
        "![](imagenes-xxxxxx/imagen-001.png)",
        "!\\[](imagenes-xxxxxx/imagen-002.png)",
    ]


def test_el_marcado_del_pdf_sale_neutralizado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Con el id fijo, `PELIGROSAS` lleva exactamente la línea de imagen que escribe la herramienta.
    monkeypatch.setattr(rapido, "_nuevo_id", lambda: CARPETA.removeprefix("imagenes-"))
    documento = pymupdf.open()
    hoja = documento.new_page()
    hoja.insert_htmlbox(pymupdf.Rect(50, 50, 545, 120), f"<h1>Marcado</h1><p>{CONTENIDO}</p>")
    y = 200
    for cadena in PELIGROSAS:
        hoja.insert_text((60, y), cadena, fontsize=11)
        y += 18
    hoja.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_pixmap())
    resultado = _convertir(tmp_path, documento.tobytes())
    contenido = _zip(resultado.ruta)
    texto = contenido["documento.md"].decode("utf-8")
    assert CONTENIDO in texto
    assert "&lt;script>" in texto
    propia = f"![]({CARPETA}/imagen-001.png)"
    assert propia in PELIGROSAS
    assert _carpeta_del_zip(resultado.ruta) == CARPETA
    _sin_marcado_activo(texto, frozenset({propia}))
    # La línea igual a la nuestra que viene del texto del PDF también sale escapada: solo queda
    # activo el enlace que escribe la herramienta.
    assert texto.splitlines().count(propia) == 1
    assert f"!\\[]({CARPETA}/imagen-001.png)" in texto
    assert set(contenido) == {"documento.md", "imagenes-xxxxxx/imagen-001.png"}


def test_el_texto_que_no_es_utf8_valido_no_tumba_la_limpieza() -> None:
    assert rapido._limpiar_markdown("a\ud800b") == b"a?b\n"


# --- Topes antes de pintar -----------------------------------------------------------------------


def _contar_pintadas(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    pintar = rapido._pintar
    llamadas: list[int] = []

    def pintar_y_contar(*argumentos: Any) -> bytes | None:
        llamadas.append(1)
        return pintar(*argumentos)

    monkeypatch.setattr(rapido, "_pintar", pintar_y_contar)
    return llamadas


def test_con_el_tope_lleno_no_se_pinta_ninguna_imagen_mas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 1)
    llamadas = _contar_pintadas(monkeypatch)
    resultado = _convertir(tmp_path, pdf_con_imagenes(3))
    assert resultado.aviso == "imagenes-omitidas"
    assert len(llamadas) == 1


def test_con_el_tope_lleno_solo_se_pinta_lo_que_parece_repetido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La misma imagen del PDF al mismo tamaño se pinta para confirmar que es la guardada."""
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 1)
    llamadas = _contar_pintadas(monkeypatch)
    resultado = _convertir(tmp_path, pdf_con_imagenes(3, distintas=False))
    assert resultado.aviso is None
    assert len(llamadas) == 3
    assert _zip(resultado.ruta)["documento.md"].count(b"![](imagenes-xxxxxx/imagen-001.png)") == 3


# --- Telemetría y carpeta propia de la conversión -------------------------------------------------


def test_la_telemetria_de_onnxruntime_queda_apagada() -> None:
    rapido._cargar_motor()
    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"


def test_la_carpeta_del_motor_se_borra_y_todo_vuelve_a_su_sitio(tmp_path: Path) -> None:
    directorio = os.getcwd()
    home = os.environ.get("HOME")
    with rapido._carpeta_del_motor(tmp_path):
        propia = tmp_path / rapido.CARPETA_MOTOR
        assert Path(os.getcwd()).resolve() == propia.resolve()
        assert os.environ["HOME"] == os.environ["XDG_CACHE_HOME"] == str(propia)
        # Lo que escribiría una biblioteca en el HOME o en el directorio actual.
        (propia / "Microsoft" / "DeveloperTools").mkdir(parents=True)
        Path(".ses").write_bytes(b"sesion")
    assert os.getcwd() == directorio
    assert os.environ.get("HOME") == home
    assert list(tmp_path.iterdir()) == []


def test_la_conversion_no_deja_nada_mas_que_el_resultado(tmp_path: Path) -> None:
    directorio = os.getcwd()
    resultado = _convertir(tmp_path, pdf_con_imagenes())
    assert {p.name for p in tmp_path.iterdir()} == {"entrada.pdf", resultado.ruta.name}
    assert os.getcwd() == directorio


def test_la_clave_de_una_zona_no_descomprime_las_imagenes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`get_image_info` con `hashes` o `xrefs` crea un `Pixmap(doc, xref)` por imagen, a
    resolución completa: la clave no puede usarlo."""
    original = pymupdf.Pixmap.__init__

    def sin_descomprimir(self: object, *argumentos: object, **opciones: object) -> None:
        if argumentos and isinstance(argumentos[0], pymupdf.Document):
            raise AssertionError("Se ha descomprimido una imagen del PDF")
        original(self, *argumentos, **opciones)  # type: ignore[arg-type]

    monkeypatch.setattr(pymupdf.Pixmap, "__init__", sin_descomprimir)
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 1)
    resultado = _convertir(tmp_path, pdf_con_imagenes(3, distintas=False))
    assert resultado.nombre_sugerido == "documento.zip"
    assert resultado.aviso is None


def test_la_clave_va_con_las_dimensiones_de_las_imagenes_de_la_zona() -> None:
    zona = pymupdf.Rect(0, 0, 100, 50)
    dentro = {"bbox": (10, 10, 20, 20), "width": 300, "height": 200, "colorspace": 3, "bpc": 8}
    fuera = {"bbox": (500, 500, 600, 600), "width": 1, "height": 1, "colorspace": 1, "bpc": 1}
    assert rapido._clave_de_zona(zona, [dentro, fuera]) == (100, 50, ((300, 200, 3, 8),))
    assert rapido._clave_de_zona(zona, [fuera]) is None


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="Solo en POSIX")
def test_la_alarma_desarmada_aunque_suene_al_desarmar() -> None:
    """Si la señal llega justo al desarmar, se reintenta: no queda armada ni sale la
    excepción."""
    anterior = signal.getsignal(signal.SIGALRM)
    alarma = rapido._Alarma()
    alarma.armar(30)
    setitimer = signal.setitimer
    llamadas: list[int] = []

    def setitimer_que_suena(*argumentos: float) -> object:
        if not llamadas:
            llamadas.append(1)
            raise rapido._TiempoAgotado
        return setitimer(*argumentos)  # type: ignore[arg-type]

    signal.setitimer = setitimer_que_suena  # type: ignore[assignment]
    try:
        alarma.desarmar()
    finally:
        signal.setitimer = setitimer  # type: ignore[assignment]
    assert llamadas == [1]
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
    assert signal.getsignal(signal.SIGALRM) == anterior


def test_si_suena_al_salir_de_la_conversion_no_queda_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La alarma suena justo al desarmarse, después de dejar el resultado: sale
    `tiempo-agotado`, no se escapa la excepción y no queda nada escrito."""
    desarmar = rapido._Alarma.desarmar
    sonadas: list[int] = []

    def desarmar_tras_sonar(self: rapido._Alarma) -> None:
        if not sonadas:
            sonadas.append(1)
            try:
                raise rapido._TiempoAgotado
            finally:
                desarmar(self)
        desarmar(self)

    monkeypatch.setattr(rapido._Alarma, "desarmar", desarmar_tras_sonar)
    assert _error(tmp_path, pdf_solo_texto()).codigo == "tiempo-agotado"
    assert _archivos(tmp_path) == {"entrada.pdf"}
