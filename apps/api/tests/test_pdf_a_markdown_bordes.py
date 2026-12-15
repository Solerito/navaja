"""`pdf-a-markdown` con PDF raros: texto que no debe perderse, rutas y marcado en el PDF, el
`.zip`, páginas en el límite, bombas de descompresión, PDF que MuPDF ve distinto que qpdf,
tiempo agotado y registros por la API.

Todos los PDF se generan aquí (PyMuPDF, pikepdf o a mano con el fixture `pdfs`).
"""

import io
import json
import logging
import re
import subprocess
import sys
import textwrap
import time
import zipfile
import zlib
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pikepdf
import pymupdf
import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, ejecutar_herramienta
from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown, rapido
from navaja_api.main import crear_app

CONTENIDO = "Zarzaparrilla"
NOMBRE = "expediente reservado ñandú 0042"
PDF = {"Content-Type": "application/pdf"}
# Lo único que puede haber en el `.zip`.
ENTRADA_ZIP = re.compile(r"documento\.md|imagenes-[a-z0-9]{6}/imagen-\d{3}\.(?:png|jpg)")
ENLACE_IMAGEN = re.compile(r"!\[\]\((imagenes-[a-z0-9]{6}/imagen-\d{3}\.(?:png|jpg))\)")


# --- PDF de prueba -------------------------------------------------------------------------------


def _pixmap(semilla: int = 0, ancho: int = 240, alto: int = 180) -> pymupdf.Pixmap:
    """Imagen con dos mitades de colores distintos (no es de un solo color ni se emborrona al
    reducirla); cada `semilla` da una imagen distinta."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, ancho, alto), False)
    pix.set_rect(pix.irect, (200, (semilla * 37) % 256, 30))
    pix.set_rect(pymupdf.IRect(0, 0, ancho // 2, alto), (30, 30, (semilla * 91) % 256))
    return pix


def _texto_y_pagina(html: str, **pagina: Any) -> tuple[pymupdf.Document, pymupdf.Page]:
    documento = pymupdf.open()
    hoja = documento.new_page(**pagina)
    hoja.insert_htmlbox(pymupdf.Rect(50, 50, 545, 480), html)
    return documento, hoja


def _con_lineas(lineas: list[str], y: float = 60, x: float = 60) -> bytes:
    """Una página con estas líneas de texto, una debajo de otra, sin más."""
    documento = pymupdf.open()
    hoja = documento.new_page()
    for linea in lineas:
        hoja.insert_text((x, y), linea, fontsize=11)
        y += 16
    return documento.tobytes()


def _con_imagenes(semillas: list[int]) -> bytes:
    """Una página por semilla, con un título y la imagen de esa semilla."""
    documento = pymupdf.open()
    for numero, semilla in enumerate(semillas, 1):
        hoja = documento.new_page()
        hoja.insert_htmlbox(
            pymupdf.Rect(50, 50, 545, 480), f"<h1>Página {numero}</h1><p>{CONTENIDO}</p>"
        )
        hoja.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_pixmap(semilla))
    return documento.tobytes()


def _flate_imagen(lado: int) -> bytes:
    """Imagen gris de `lado`×`lado` (mitad negra, mitad blanca) comprimida con Flate: pesa
    centenares de KiB y descomprimida, `lado`² bytes."""
    compresor = zlib.compressobj(9)
    fila = bytes(lado // 2) + b"\xff" * (lado - lado // 2)
    return b"".join(compresor.compress(fila) for _ in range(lado)) + compresor.flush()


def _pdf_bomba(a_mano: Callable[..., bytes], lado: int) -> bytes:
    flujo = _flate_imagen(lado)
    contenido = (
        b"q 300 0 0 300 100 300 cm /Im1 Do Q "
        b"BT /F1 12 Tf 60 760 Td (Zarzaparrilla primera linea del cuerpo) Tj "
        b"0 -16 Td (segunda linea del cuerpo del documento) Tj "
        b"0 -16 Td (tercera linea del cuerpo del documento) Tj ET"
    )
    return a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
            b" /Resources << /Font << /F1 5 0 R >> /XObject << /Im1 6 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray"
            b" /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
            % (lado, lado, len(flujo))
            + flujo
            + b"\nendstream",
        ]
    )


def _pdf_count(a_mano: Callable[..., bytes], count: bytes) -> bytes:
    """Una página de texto con `/Count` de `count`: qpdf cuenta los hijos de verdad (1) y
    MuPDF se fía de `/Count`."""
    contenido = b"BT /F1 12 Tf 60 500 Td (Zarzaparrilla) Tj ET"
    return a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count " + count + b" >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
            b" /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
    )


# --- Utilidades ----------------------------------------------------------------------------------


def _convertir(carpeta: Path, datos: bytes, nombre: str = "entrada.pdf") -> Resultado:
    entrada = carpeta / nombre
    entrada.write_bytes(datos)
    return ejecutar_herramienta(pdf_a_markdown, [entrada], carpeta, Opciones())


def _error(carpeta: Path, datos: bytes, nombre: str = "entrada.pdf") -> ErrorHerramienta:
    with pytest.raises(ErrorHerramienta) as error:
        _convertir(carpeta, datos, nombre)
    return error.value


def _archivos(carpeta: Path) -> set[str]:
    return {ruta.relative_to(carpeta).as_posix() for ruta in carpeta.rglob("*") if ruta.is_file()}


def _markdown(resultado: Resultado) -> str:
    if resultado.nombre_sugerido == "documento.zip":
        with zipfile.ZipFile(resultado.ruta) as archivo:
            return archivo.read("documento.md").decode("utf-8")
    return resultado.ruta.read_text(encoding="utf-8")


def _comprobar_zip(ruta: Path) -> tuple[str, set[str]]:
    """El `.zip` solo lleva `documento.md` y sus imágenes, con nombres fijos, sin carpetas, sin
    rutas fuera de su carpeta ni enlaces simbólicos; todas las imágenes en una sola carpeta
    `imagenes-<id>/`; cada imagen está enlazada desde el `.md` y cada enlace a una imagen tiene
    su imagen. Devuelve el `.md` y las imágenes."""
    with zipfile.ZipFile(ruta) as archivo:
        assert archivo.testzip() is None
        entradas = archivo.infolist()
        nombres = [entrada.filename for entrada in entradas]
        assert len(nombres) == len(set(nombres)), "Entradas repetidas"
        for entrada in entradas:
            assert ENTRADA_ZIP.fullmatch(entrada.filename), entrada.filename
            assert not entrada.is_dir()
            tipo = (entrada.external_attr >> 16) & 0o170000
            assert tipo in (0, 0o100000), f"{entrada.filename} no es un archivo normal"
        assert "documento.md" in nombres
        texto = archivo.read("documento.md").decode("utf-8")
        for nombre in nombres:
            if nombre != "documento.md":
                assert archivo.read(nombre).startswith(b"\x89PNG\r\n\x1a\n")
    imagenes = set(nombres) - {"documento.md"}
    assert imagenes, "Un .zip sin imágenes debería ser un .md"
    assert len({nombre.split("/")[0] for nombre in imagenes}) == 1, imagenes
    assert set(ENLACE_IMAGEN.findall(texto)) == imagenes
    return texto, imagenes


def _sin_carpeta(rutas: Iterable[str]) -> list[str]:
    """Los nombres de las imágenes sin su carpeta (`imagenes-<id>/`, al azar), en el mismo
    orden."""
    return [ruta.split("/", 1)[1] for ruta in rutas]


@pytest.fixture(scope="module", autouse=True)
def _motor_cargado() -> None:
    """La primera carga del modelo tarda: se hace una vez, fuera de las pruebas."""
    rapido._cargar_motor()


# --- El texto no se pierde -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "lineas",
    [
        [f"{CONTENIDO} es la única línea del documento."],
        [
            f"Ana {CONTENIDO}",
            "Calle Falsa 123",
            "Ciudad Inventada",
            "",
            "Estimada señora:",
            "Le escribo para comunicarle una cosa importante.",
            "Un saludo.",
        ],
    ],
    ids=["una-linea", "carta-con-remitente-arriba"],
)
def test_el_texto_de_una_pagina_corta_no_se_pierde(tmp_path: Path, lineas: list[str]) -> None:
    """El modelo de maquetación marca a veces como cabecera o pie de página una línea suelta o
    las primeras líneas de una carta; quitarlas deja el `.md` sin el texto del PDF."""
    texto = _markdown(_convertir(tmp_path, _con_lineas(lineas)))
    for linea in lineas:
        assert linea in texto


@pytest.mark.parametrize("giro", [90, 180, 270])
def test_una_pagina_girada_conserva_su_texto(tmp_path: Path, giro: int) -> None:
    """Una página apaisada con `/Rotate` (muy habitual en tablas anchas) no pierde el texto."""
    documento, hoja = _texto_y_pagina(
        "<h1>Informe apaisado</h1>"
        + f"<p>Párrafo del cuerpo con la palabra {CONTENIDO} y algo más de texto.</p>" * 6
    )
    hoja.set_rotation(giro)
    texto = _markdown(_convertir(tmp_path, documento.tobytes()))
    assert CONTENIDO in texto


def test_una_pagina_girada_extrae_bien_su_imagen(tmp_path: Path) -> None:
    """La zona de la imagen se pinta en la página girada: sale la imagen, apaisada."""
    documento, hoja = _texto_y_pagina(f"<h1>Girada</h1><p>{CONTENIDO}</p>")
    hoja.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_pixmap())
    hoja.set_rotation(90)
    resultado = _convertir(tmp_path, documento.tobytes())
    assert resultado.nombre_sugerido == "documento.zip"
    _, imagenes = _comprobar_zip(resultado.ruta)
    with zipfile.ZipFile(resultado.ruta) as archivo:
        png = archivo.read(imagenes.pop())
    imagen = pymupdf.Pixmap(png)
    # 300 × 225 puntos girados 90°: más alta que ancha.
    assert imagen.height > imagen.width
    assert not imagen.is_unicolor


def test_una_celda_con_una_barra_no_rompe_la_tabla(tmp_path: Path) -> None:
    """Una `|` dentro de una celda va escapada: todas las filas de la tabla tienen las mismas
    columnas."""
    documento, hoja = _texto_y_pagina(f"<h1>Tabla</h1><p>Texto antes de la tabla: {CONTENIDO}.</p>")
    filas = [["Nombre", "Valor|raro", "Nota"], ["a|b", "1", "x"], ["c", "2", "y"], ["d", "3", "z"]]
    for i, fila in enumerate(filas):
        for j, celda in enumerate(fila):
            rect = pymupdf.Rect(60 + j * 150, 320 + i * 22, 60 + (j + 1) * 150, 320 + (i + 1) * 22)
            hoja.draw_rect(rect, color=(0, 0, 0), width=0.8)
            hoja.insert_text((rect.x0 + 5, rect.y1 - 7), celda, fontsize=11)
    texto = _markdown(_convertir(tmp_path, documento.tobytes()))
    filas_md = [linea for linea in texto.splitlines() if linea.startswith("|")]
    assert len(filas_md) == len(filas) + 1, texto
    columnas = {len(re.findall(r"(?<!\\)\|", linea)) for linea in filas_md}
    assert columnas == {4}, texto


# --- Rutas y marcado dentro del PDF --------------------------------------------------------------


def test_rutas_y_marcado_en_el_pdf_no_cambian_el_zip(tmp_path: Path) -> None:
    """Título, autor, adjuntos y texto con rutas, HTML y enlaces de Obsidian: el `.zip` sigue
    teniendo solo sus nombres fijos y los enlaces que genera la herramienta."""
    documento, hoja = _texto_y_pagina(f"<h1>Adjuntos</h1><p>{CONTENIDO}</p>")
    y = 300
    for linea in (
        "![](../../etc/passwd)",
        "![[../secreto.png]]",
        "<script>alert(1)</script>",
        "..\\..\\windows\\win.ini",
        "imagenes/imagen-999.png",
    ):
        hoja.insert_text((60, y), linea, fontsize=11)
        y += 16
    hoja.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_pixmap())
    documento.set_metadata({"title": "../../titulo", "author": "/etc/passwd", "subject": "C:\\x"})
    documento.embfile_add("../../fuera.png", b"\x89PNG adjunto", filename="../../fuera.png")
    resultado = _convertir(tmp_path, documento.tobytes(), nombre=f"{NOMBRE}.pdf")

    assert resultado.nombre_sugerido == "documento.zip"
    texto, imagenes = _comprobar_zip(resultado.ruta)
    assert _sin_carpeta(imagenes) == ["imagen-001.png"]
    assert CONTENIDO in texto
    assert NOMBRE not in texto
    assert "fuera.png" not in texto
    assert _archivos(tmp_path) == {f"{NOMBRE}.pdf", "documento.zip"}


@pytest.mark.parametrize(
    "semillas",
    [[1, 2, 3], [1, 1, 1], [1, 2, 1, 2]],
    ids=["distintas", "repetidas", "alternas"],
)
def test_cada_imagen_del_zip_esta_enlazada_y_cada_enlace_tiene_su_imagen(
    tmp_path: Path, semillas: list[int]
) -> None:
    resultado = _convertir(tmp_path, _con_imagenes(semillas))
    texto, imagenes = _comprobar_zip(resultado.ruta)
    assert len(imagenes) == len(set(semillas))
    assert len(ENLACE_IMAGEN.findall(texto)) == len(semillas)
    assert resultado.aviso is None


def test_una_imagen_repetida_tras_el_tope_sigue_enlazada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el tope lleno, una imagen que ya está guardada no cuenta otra vez: se enlaza."""
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 1)
    resultado = _convertir(tmp_path, _con_imagenes([1, 2, 1]))
    assert resultado.aviso == "imagenes-omitidas"
    texto, imagenes = _comprobar_zip(resultado.ruta)
    assert _sin_carpeta(imagenes) == ["imagen-001.png"]
    assert ENLACE_IMAGEN.findall(texto) == list(imagenes) * 2


def test_si_todas_las_imagenes_pasan_del_tope_sale_un_md_con_aviso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 0)
    resultado = _convertir(tmp_path, _con_imagenes([1, 2]))
    assert (resultado.nombre_sugerido, resultado.aviso) == ("documento.md", "imagenes-omitidas")
    assert "![](" not in resultado.ruta.read_text(encoding="utf-8")
    assert _archivos(tmp_path) == {"entrada.pdf", "documento.md"}


# --- Imágenes enormes ----------------------------------------------------------------------------


def test_una_bomba_de_descompresion_se_reduce_y_no_deja_nada_de_mas(
    tmp_path: Path, pdfs: Any
) -> None:
    """Una imagen de 12 000 × 12 000 píxeles (137 MiB sin comprimir) en un PDF de unos cientos
    de KiB: sale pintada a 150 ppp en su zona, no a su tamaño."""
    datos = _pdf_bomba(pdfs.a_mano, 12_000)
    assert len(datos) < 1024 * 1024
    resultado = _convertir(tmp_path, datos)
    texto = _markdown(resultado)
    assert CONTENIDO in texto
    if resultado.nombre_sugerido == "documento.zip":
        _, imagenes = _comprobar_zip(resultado.ruta)
        with zipfile.ZipFile(resultado.ruta) as archivo:
            for nombre in imagenes:
                imagen = pymupdf.Pixmap(archivo.read(nombre))
                assert imagen.width * imagen.height <= rapido.MAXIMO_PIXELES_IMAGEN * 1.02
    else:
        assert resultado.aviso == "imagenes-omitidas"
    assert _archivos(tmp_path) == {"entrada.pdf", resultado.nombre_sugerido}


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_AS (solo Linux)")
def test_una_bomba_de_descompresion_cabe_en_la_memoria_del_trabajo(
    tmp_path: Path, pdfs: Any
) -> None:
    """Con el límite de memoria del trabajo (`NAVAJA_MEMORIA_TRABAJO_MB`), una imagen de
    30 000 × 30 000 (858 MiB sin comprimir): el proceso no muere; o sale el resultado (con la
    imagen o con el aviso) o un código, y en la carpeta no queda nada a medias."""
    entrada = tmp_path / "entrada.pdf"
    entrada.write_bytes(_pdf_bomba(pdfs.a_mano, 30_000))
    memoria = Config(carpeta_trabajos=tmp_path).memoria_trabajo_bytes
    codigo = textwrap.dedent(
        """
        import json, resource, sys
        from pathlib import Path
        memoria = int(sys.argv[3])
        resource.setrlimit(resource.RLIMIT_AS, (memoria, memoria))
        from navaja_api.herramientas.contrato import ErrorHerramienta
        from navaja_api.herramientas.pdf_a_markdown import rapido
        try:
            r = rapido.convertir(Path(sys.argv[1]), Path(sys.argv[2]), paginas_maximas=300)
            print(json.dumps({"nombre": r.nombre_sugerido, "aviso": r.aviso}))
        except ErrorHerramienta as e:
            print(json.dumps({"codigo": e.codigo}))
        """
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo, str(entrada), str(tmp_path), str(memoria)],
        capture_output=True,
        text=True,
        timeout=200,
    )
    assert salida.returncode == 0, salida.returncode
    datos = json.loads(salida.stdout.strip().splitlines()[-1])
    if "codigo" in datos:
        assert datos["codigo"] in ("desconocido", "tiempo-agotado")
        assert _archivos(tmp_path) == {"entrada.pdf"}
    else:
        assert _archivos(tmp_path) == {"entrada.pdf", datos["nombre"]}
        if datos["nombre"] == "documento.md":
            assert datos["aviso"] == "imagenes-omitidas"


# --- Páginas -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ancho", "alto", "admitida"),
    [(5000, 5000, True), (5000, 5001, False), (100_000, 250, True), (100_000, 251, False)],
    ids=["justo-en-el-limite", "un-punto-por-encima", "tira-en-el-limite", "tira-por-encima"],
)
def test_area_de_pagina_en_el_limite(
    tmp_path: Path, ancho: float, alto: float, admitida: bool
) -> None:
    documento = pymupdf.open()
    documento.new_page(width=ancho, height=alto)
    datos = documento.tobytes()
    if admitida:
        resultado = _convertir(tmp_path, datos)
        assert resultado.ruta.stat().st_size > 0
    else:
        assert _error(tmp_path, datos).codigo == "desconocido"
        assert _archivos(tmp_path) == {"entrada.pdf"}


def test_una_pagina_enorme_tras_una_normal_tambien_se_rechaza(tmp_path: Path) -> None:
    documento = pymupdf.open()
    documento.new_page()
    documento.new_page(width=14400, height=14400)
    assert _error(tmp_path, documento.tobytes()).codigo == "desconocido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_user_unit_que_agranda_la_pagina_se_rechaza(tmp_path: Path, pdfs: Any) -> None:
    """`/UserUnit` multiplica el tamaño de la página: MuPDF la ve enorme y no se pinta."""
    datos = pdfs.a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /UserUnit 75000 >>",
        ]
    )
    assert _error(tmp_path, datos).codigo == "desconocido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


@pytest.mark.parametrize(
    "caja", [b"[0 0 0 0]", b"[595 842 0 0]", b"[0 0 1e9 1e9]"], ids=["vacia", "invertida", "1e9"]
)
def test_mediabox_rara_no_deja_un_resultado_vacio(tmp_path: Path, pdfs: Any, caja: bytes) -> None:
    datos = pdfs.a_mano(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox " + caja + b" >>",
        ]
    )
    try:
        resultado = _convertir(tmp_path, datos)
    except ErrorHerramienta as error:
        assert error.codigo in ("pdf-danado", "desconocido")
        assert _archivos(tmp_path) == {"entrada.pdf"}
    else:
        assert resultado.ruta.stat().st_size > 0
        assert _archivos(tmp_path) == {"entrada.pdf", resultado.nombre_sugerido}


def test_301_paginas_no_se_convierte(tmp_path: Path, pdfs: Any) -> None:
    assert _error(tmp_path, pdfs.con_pikepdf(301)).codigo == "demasiadas-paginas"
    assert _archivos(tmp_path) == {"entrada.pdf"}


@pytest.mark.parametrize("count", [b"2", b"300", b"1000000"])
def test_si_mupdf_cuenta_otras_paginas_que_qpdf_no_es_un_fallo_desconocido(
    tmp_path: Path, pdfs: Any, count: bytes
) -> None:
    """`/Count` no coincide con los hijos: qpdf ve una página y MuPDF no puede abrir el
    documento. Es un PDF dañado (o se convierte), no un fallo de la herramienta."""
    datos = _pdf_count(pdfs.a_mano, count)
    with pikepdf.open(io.BytesIO(datos)) as pdf:
        assert len(pdf.pages) == 1
    try:
        resultado = _convertir(tmp_path, datos)
    except ErrorHerramienta as error:
        assert error.codigo in ("pdf-danado", "demasiadas-paginas")
        assert _archivos(tmp_path) == {"entrada.pdf"}
    else:
        assert CONTENIDO in _markdown(resultado)


# --- Entradas rotas ------------------------------------------------------------------------------


@pytest.mark.parametrize("fraccion", [0.3, 0.6, 0.9, 0.99])
def test_un_pdf_truncado_da_un_resultado_o_pdf_danado(tmp_path: Path, fraccion: float) -> None:
    documento, _ = _texto_y_pagina(f"<h1>Truncado</h1><p>{CONTENIDO}</p>")
    datos = documento.tobytes()
    try:
        resultado = _convertir(tmp_path, datos[: int(len(datos) * fraccion)])
    except ErrorHerramienta as error:
        assert error.codigo == "pdf-danado"
        assert _archivos(tmp_path) == {"entrada.pdf"}
    else:
        assert resultado.ruta.stat().st_size > 0
        assert _archivos(tmp_path) == {"entrada.pdf", resultado.nombre_sugerido}


@pytest.mark.parametrize(
    ("datos", "codigo"),
    [
        (b"", "no-es-pdf"),
        (b"MZ\x90\x00 esto no es un PDF", "no-es-pdf"),
        (b"%PDF-1.7\n", "pdf-danado"),
        (b"%PDF-1.4\n" + b"\x00" * 4096, "pdf-danado"),
    ],
    ids=["vacio", "ejecutable", "solo-cabecera", "cabecera-y-ceros"],
)
def test_lo_que_no_es_un_pdf_da_su_codigo(tmp_path: Path, datos: bytes, codigo: str) -> None:
    assert _error(tmp_path, datos, nombre=f"{NOMBRE}.pdf").codigo == codigo
    assert _archivos(tmp_path) == {f"{NOMBRE}.pdf"}


def test_un_pdf_con_contrasena_de_apertura(tmp_path: Path, pdfs: Any) -> None:
    datos = pdfs.con_pikepdf(encryption=pikepdf.Encryption(owner="dueño", user="abrir"))
    assert _error(tmp_path, datos).codigo == "pdf-protegido"
    assert _archivos(tmp_path) == {"entrada.pdf"}


# --- Tiempo --------------------------------------------------------------------------------------


@pytest.mark.parametrize("imagenes", [False, True], ids=["md", "zip"])
def test_si_se_acaba_el_tiempo_justo_al_dejar_el_resultado_no_queda_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, imagenes: bool
) -> None:
    """La alarma puede sonar después de renombrar el resultado y antes de retirarse: el
    resultado ya escrito también se borra."""
    reemplazar = rapido.os.replace

    def reemplazar_y_agotar(origen: Any, destino: Any) -> None:
        reemplazar(origen, destino)
        raise rapido._TiempoAgotado

    monkeypatch.setattr(rapido.os, "replace", reemplazar_y_agotar)
    datos = _con_imagenes([1]) if imagenes else _con_lineas([CONTENIDO] * 20, y=200)
    assert _error(tmp_path, datos).codigo == "tiempo-agotado"
    assert _archivos(tmp_path) == {"entrada.pdf"}


def test_si_se_acaba_el_tiempo_al_analizar_no_queda_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Corta a mitad del análisis de maquetación (lo que hace la alarma en POSIX)."""
    from pymupdf4llm.helpers import document_layout

    def analizar(*_argumentos: object, **_opciones: object) -> object:
        raise rapido._TiempoAgotado

    monkeypatch.setattr(document_layout, "parse_document", analizar)
    assert _error(tmp_path, _con_imagenes([1])).codigo == "tiempo-agotado"
    assert _archivos(tmp_path) == {"entrada.pdf"}


# --- Por la API ----------------------------------------------------------------------------------


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, Any]:
    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _registros_del_servidor(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(
        f"{r.name} {r.getMessage()}"
        for r in caplog.records
        if not r.name.startswith(("httpx2", "httpcore2"))
    )


def test_por_la_api_no_registra_nada_del_pdf_y_borra_la_carpeta_al_descargar(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    datos = _con_imagenes([1, 2])
    base = tmp_path / "base"
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(Config(carpeta_trabajos=base))) as c:
        respuesta = c.post(
            "/api/trabajos",
            params={"herramienta": "pdf-a-markdown", "nombre": f"{NOMBRE}.pdf"},
            content=datos,
            headers={
                **PDF,
                "Content-Disposition": f'attachment; filename="{NOMBRE}.pdf"'.encode(),
            },
        )
        assert respuesta.status_code == 202
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(c, id_trabajo)
        assert estado["estado"] == "terminado", estado
        # Solo queda el resultado: la entrada ya no está.
        assert {p.name for p in (base / id_trabajo).iterdir()} == {"documento.zip"}
        descarga = c.get(f"/api/trabajos/{id_trabajo}/resultado")
        assert descarga.status_code == 200
        assert not (base / id_trabajo).exists()
        assert c.get(f"/api/trabajos/{id_trabajo}/resultado").status_code == 404
    salida, errores = capfd.readouterr()
    registros = _registros_del_servidor(caplog) + salida + errores
    for prohibido in (NOMBRE, CONTENIDO, "Página 1", id_trabajo, str(base)):
        assert prohibido not in registros
    assert "herramienta=pdf-a-markdown" in registros
    with zipfile.ZipFile(io.BytesIO(descarga.content)) as archivo:
        nombres = set(archivo.namelist()) - {"documento.md"}
        assert "documento.md" in archivo.namelist()
    assert sorted(_sin_carpeta(nombres)) == ["imagen-001.png", "imagen-002.png"]
    assert all(ENTRADA_ZIP.fullmatch(nombre) for nombre in nombres)


def test_por_la_api_un_error_de_la_herramienta_borra_la_carpeta(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    documento = pymupdf.open()
    documento.new_page(width=14400, height=14400)
    base = tmp_path / "base"
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(Config(carpeta_trabajos=base))) as c:
        respuesta = c.post(
            "/api/trabajos",
            params={"herramienta": "pdf-a-markdown"},
            content=documento.tobytes(),
            headers=PDF,
        )
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(c, id_trabajo)
        assert (estado["estado"], estado["codigo"]) == ("error", "desconocido")
        limite = time.monotonic() + 10
        while (base / id_trabajo).exists() and time.monotonic() < limite:
            time.sleep(0.05)
        assert not (base / id_trabajo).exists()
    assert "resultado=desconocido" in _registros_del_servidor(caplog)
