"""`pdf-a-markdown` con un corpus de PDF de referencia: documentos que se parecen a los de verdad
(informe, dos columnas, página girada, código, escaneados) y el Markdown que debe salir de cada
uno, comparado exacto.

Los PDF se generan aquí con PyMuPDF y sus fuentes integradas (nada del sistema, ningún binario ni
PDF de terceros en el repositorio). Los Markdown esperados están en
`tests/referencia/pdf_a_markdown/<caso>.md`. Son lo que la herramienta debe dar, no lo que
daba cuando se escribió la prueba: un defecto conocido del que no se ha arreglado va en su propio
caso con `xfail(strict=True)` y apuntado en `docs/tareas.md`, nunca dentro del esperado.

Para regenerar los esperados (al cambiar la conversión a propósito):

    NAVAJA_ACTUALIZAR_REFERENCIA=1 uv run pytest tests/test_pdf_a_markdown_referencia.py

Reescribe los `.md` y salta esas pruebas, para que no pasen en verde sin querer. Después hay que
leer el diff de `tests/referencia/` a mano, línea a línea, antes de aceptarlo: el diff es la
revisión. Con la variable `CI` definida no reescribe nada y las pruebas fallan. El motor tarda
algo más de un segundo por página, así que el corpus combina varios casos en pocos documentos.
"""

import os
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pymupdf
import pytest

from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, ejecutar_herramienta
from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown, rapido

CARPETA_REFERENCIA = Path(__file__).parent / "referencia" / "pdf_a_markdown"
VARIABLE = "NAVAJA_ACTUALIZAR_REFERENCIA"
# El `<id>` al azar de la carpeta de imágenes se fija para que el esperado sea estable.
ID_FIJO = "ref123"
CARPETA_IMAGENES = f"imagenes-{ID_FIJO}"
ANCHO, ALTO = 595, 842


@pytest.fixture(scope="module", autouse=True)
def _motor_cargado() -> None:
    """Carga el motor una vez: la primera carga del modelo tarda."""
    rapido._cargar_motor()


@pytest.fixture(autouse=True)
def _id_fijo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rapido, "_nuevo_id", lambda: ID_FIJO)


# --- Piezas para dibujar los PDF -----------------------------------------------------------------


def _texto_html(
    pagina: pymupdf.Page, x0: float, y0: float, x1: float, y1: float, html: str
) -> None:
    """Un cuadro de HTML en la página, con la hoja de estilo sencilla de todos los casos."""
    estilo = (
        "body { font-family: sans-serif; font-size: 11pt; } "
        "h1 { font-size: 22pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; } "
        "p, li { margin: 0 0 6pt 0; }"
    )
    resto, _escala = pagina.insert_htmlbox(
        pymupdf.Rect(x0, y0, x1, y1), html, css=estilo, scale_low=1
    )
    assert resto >= 0, "El texto no cabe en el cuadro"


def _cabecera_y_pie(pagina: pymupdf.Page, numero: int, total: int) -> None:
    """Cabecera y pie que se repiten en todas las páginas, con «Página N de M»."""
    pagina.insert_text((50, 34), "Cooperativa Agrícola del Valle - Informe anual", fontsize=9)
    pagina.draw_line((50, 40), (ANCHO - 50, 40), width=0.5)
    pagina.draw_line((50, ALTO - 44), (ANCHO - 50, ALTO - 44), width=0.5)
    pagina.insert_text((ANCHO - 120, ALTO - 30), f"Página {numero} de {total}", fontsize=9)


def _imagen_de_barras(ancho: int = 300, alto: int = 200) -> pymupdf.Pixmap:
    """Un gráfico de barras de colores planos (sale como PNG), siempre igual."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, ancho, alto), False)
    pix.set_rect(pix.irect, (250, 250, 250))
    colores = [(200, 60, 50), (50, 120, 200), (60, 170, 90), (230, 170, 40)]
    for indice, color in enumerate(colores):
        alto_barra = 40 + 38 * indice
        pix.set_rect(
            pymupdf.IRect(25 + 65 * indice, alto - 10 - alto_barra, 70 + 65 * indice, alto - 10),
            color,
        )
    return pix


def _imagen_escaneada(semilla: int) -> pymupdf.Pixmap:
    """Una «hoja escaneada»: fondo claro y líneas oscuras de largo distinto."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 420), False)
    pix.set_rect(pix.irect, (235, 235, 230))
    for linea in range(12):
        largo = 120 + ((linea * 37 + semilla * 53) % 140)
        pix.set_rect(pymupdf.IRect(20, 30 + linea * 28, 20 + largo, 40 + linea * 28), (20, 20, 20))
    return pix


# --- Los documentos del corpus -------------------------------------------------------------------


def pdf_informe() -> bytes:
    """Informe de tres páginas con cabecera y pie repetidos («Página N de 3»): títulos de tres
    niveles, párrafos con tildes, ñ y signos de apertura, listas con viñetas, numeradas y
    anidadas, una tabla con bordes, una imagen con su pie y una nota al pie."""
    documento = pymupdf.open()

    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _cabecera_y_pie(pagina, 1, 3)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        ALTO - 60,
        """
        <h1>Informe de la campaña 2025</h1>
        <p>Este informe resume el trabajo de la cooperativa durante el año pasado. ¿Qué ha
        cambiado? ¡Mucho! La cosecha de uva, el aceite y la miel han superado las previsiones,
        pese a la sequía del verano en la comarca.</p>
        <h2>Resultados principales</h2>
        <p>Los resultados se agrupan en tres bloques que se explican a continuación.</p>
        <h3>Producción</h3>
        <ul>
        <li>Uva: 1.250 toneladas, un 8 % más que en 2024</li>
        <li>Aceite: 310.000 litros de aceite de oliva virgen extra</li>
        <li>Miel: 18 toneladas de miel de romero y de azahar</li>
        </ul>
        <h3>Prioridades para el año próximo</h3>
        <ol>
        <li>Renovar el riego por goteo en las parcelas del norte</li>
        <li>Contratar a dos técnicos agrícolas</li>
        <li>Abrir la tienda en línea</li>
        </ol>
        <h3>Socios</h3>
        <ul>
        <li>Nuevas altas
        <ul><li>Quince familias de Villanueva</li><li>Siete jóvenes agricultores</li></ul>
        </li>
        <li>Bajas: tres, por jubilación</li>
        </ul>
        """,
    )

    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _cabecera_y_pie(pagina, 2, 3)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        200,
        """
        <h2>Ventas por trimestre</h2>
        <p>La tabla siguiente recoge las ventas y los gastos, en miles de euros, de cada
        trimestre del año.</p>
        """,
    )
    filas = [["Trimestre", "Ventas", "Gastos", "Saldo"]] + [
        [f"Trimestre {i}", str(120 + 35 * i), str(80 + 12 * i), str(40 + 23 * i)]
        for i in range(1, 5)
    ]
    x0, y0, ancho_celda, alto_celda = 60, 215, 110, 24
    for i, fila in enumerate(filas):
        for j, celda in enumerate(fila):
            rect = pymupdf.Rect(
                x0 + j * ancho_celda,
                y0 + i * alto_celda,
                x0 + (j + 1) * ancho_celda,
                y0 + (i + 1) * alto_celda,
            )
            pagina.draw_rect(rect, color=(0, 0, 0), width=0.8)
            pagina.insert_text((rect.x0 + 6, rect.y1 - 8), celda, fontsize=11)
    _texto_html(
        pagina,
        50,
        360,
        ANCHO - 50,
        ALTO - 60,
        """
        <p>El saldo de todo el año fue positivo y permite afrontar las inversiones previstas
        sin pedir un préstamo nuevo a la caja rural.</p>
        <p>Además, la cooperativa mantiene a la sombra de la bodega el almacén de las botellas
        de reserva, que cada otoño se vuelven a contar una a una.</p>
        """,
    )

    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _cabecera_y_pie(pagina, 3, 3)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        250,
        """
        <h2>Evolución de las ventas</h2>
        <p>El siguiente gráfico muestra cómo han crecido las ventas del aceite en los cuatro
        últimos trimestres del año.<sup>1</sup></p>
        """,
    )
    pagina.insert_image(pymupdf.Rect(150, 270, 450, 470), pixmap=_imagen_de_barras())
    _texto_html(
        pagina,
        150,
        475,
        450,
        520,
        "<p style='font-size: 9pt;'>Figura 1. Ventas de aceite por trimestre.</p>",
    )
    pagina.insert_text(
        (50, ALTO - 80),
        "1 Cifras provisionales, pendientes de la auditoría de enero.",
        fontsize=8,
    )
    return documento.tobytes()


def pdf_dos_columnas() -> bytes:
    """Una página con el texto a dos columnas: se lee entera la de la izquierda y después la de
    la derecha."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        110,
        "<h1>La vida en el pueblo</h1>",
    )
    _texto_html(
        pagina,
        50,
        130,
        285,
        500,
        """
        <p>Columna izquierda, primer párrafo. Por la mañana, el pueblo despierta con el sonido
        de las campanas y el olor del pan recién hecho en el horno de la plaza.</p>
        <p>Columna izquierda, segundo párrafo. Los niños caminan hasta la escuela por el
        sendero del río, donde las cigüeñas anidan en lo alto de la torre.</p>
        """,
    )
    _texto_html(
        pagina,
        310,
        130,
        545,
        500,
        """
        <p>Columna derecha, primer párrafo. Al mediodía llegan los pastores con las ovejas y el
        mercado se llena de quesos, embutidos y verduras de la huerta cercana.</p>
        <p>Columna derecha, segundo párrafo. Por la tarde, los mayores juegan al dominó bajo
        los soportales mientras comentan las noticias de la semana.</p>
        """,
    )
    return documento.tobytes()


def pdf_paginas_giradas() -> bytes:
    """Dos páginas con el texto escrito en horizontal y la página girada (90 y 270 grados),
    como las que deja un visor o un escáner: el texto se tiene que seguir leyendo."""
    documento = pymupdf.open()
    for giro, titulo in ((90, "Plano de la finca"), (270, "Calendario de riego")):
        pagina = documento.new_page(width=ANCHO, height=ALTO)
        _texto_html(
            pagina,
            50,
            60,
            ANCHO - 50,
            400,
            f"""
            <h1>{titulo}</h1>
            <p>Esta página está girada {giro} grados, pero el texto sigue siendo legible. El
            riego empieza al amanecer y termina antes de que apriete el calor del mediodía.</p>
            """,
        )
        pagina.set_rotation(giro)
    return documento.tobytes()


def pdf_codigo_y_caracteres_especiales() -> bytes:
    """Texto monoespaciado (un bloque de código y código en línea) y texto con caracteres que
    tienen que salir escapados: corchetes, ángulos, acentos graves, barras invertidas y barras
    verticales."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        200,
        """
        <h1>Notas técnicas</h1>
        <p>El programa de la bodega calcula el total con esta función.</p>
        """,
    )
    for indice, linea in enumerate(
        [
            "def total(botellas, precio):",
            "    importe = botellas * precio",
            "    return importe",
        ]
    ):
        pagina.insert_text((70, 215 + 14 * indice), linea, fontname="cour", fontsize=10)
    _texto_html(
        pagina,
        50,
        280,
        ANCHO - 50,
        ALTO - 60,
        """
        <p>Los enlaces [de ejemplo](https://ejemplo.invalid) no deben activarse, ni las
        etiquetas como &lt;b&gt;negrita&lt;/b&gt; o &lt;script&gt;alert(1)&lt;/script&gt;.</p>
        <p>Para ver los ficheros se usa la orden <span style="font-family: monospace;">ls -la</span>
        en la terminal, y se ve en <b>negrita</b> lo importante.</p>
        <p>Tampoco los acentos graves `así`, ni una ruta como C:\\datos\\bodega, ni una barra
        vertical | suelta, ni un enlace de Obsidian [[otra nota]].</p>
        """,
    )
    return documento.tobytes()


def pdf_escaneado_parcial() -> bytes:
    """Dos páginas de texto con una escaneada en medio."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        400,
        "<h1>Acta de la reunión</h1><p>Se abre la sesión con todos los socios presentes.</p>",
    )
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pagina.rect, pixmap=_imagen_escaneada(1), keep_proportion=False)
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        400,
        "<h2>Cierre</h2><p>Se levanta la sesión a las ocho de la tarde.</p>",
    )
    return documento.tobytes()


def pdf_escaneado_entero() -> bytes:
    documento = pymupdf.open()
    for semilla in range(3):
        pagina = documento.new_page(width=ANCHO, height=ALTO)
        pagina.insert_image(pagina.rect, pixmap=_imagen_escaneada(semilla), keep_proportion=False)
    return documento.tobytes()


def pdf_escaneado_con_ocr_invisible() -> bytes:
    """Una hoja escaneada con el texto reconocido encima, invisible (modo de dibujo 3): tiene
    texto, así que se convierte."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pagina.rect, pixmap=_imagen_escaneada(2), keep_proportion=False)
    texto = (
        "Contrato de arrendamiento. En el pueblo, a quince de marzo, se reúnen las partes "
        "para firmar el contrato."
    )
    pagina.insert_textbox(pymupdf.Rect(50, 80, ANCHO - 50, 300), texto, fontsize=12, render_mode=3)
    return documento.tobytes()


# --- El corpus -----------------------------------------------------------------------------------


class Caso(NamedTuple):
    pdf: Callable[[], bytes]
    zip: bool = False
    """Si el resultado es un `.zip` (lleva imágenes) en vez de un `.md`."""
    entradas_del_zip: frozenset[str] = frozenset()
    aviso: str | None = None


CASOS: dict[str, Caso] = {
    "informe": Caso(
        pdf_informe,
        zip=True,
        entradas_del_zip=frozenset({"documento.md", f"{CARPETA_IMAGENES}/imagen-001.png"}),
    ),
    "dos-columnas": Caso(pdf_dos_columnas),
    "paginas-giradas": Caso(pdf_paginas_giradas),
    "codigo-y-caracteres-especiales": Caso(pdf_codigo_y_caracteres_especiales),
    "escaneado-parcial": Caso(pdf_escaneado_parcial, aviso="paginas-escaneadas"),
    "escaneado-con-ocr-invisible": Caso(pdf_escaneado_con_ocr_invisible),
}


def _markdown(resultado: Resultado) -> str:
    if resultado.nombre_sugerido == "documento.md":
        return resultado.ruta.read_text(encoding="utf-8")
    with zipfile.ZipFile(resultado.ruta) as archivo:
        return archivo.read("documento.md").decode("utf-8")


def _comparar(nombre: str, obtenido: str, *, regenerable: bool = True) -> None:
    """Compara con `<nombre>.md` de la carpeta de referencia, o lo reescribe con la variable de
    entorno (ver el principio del módulo). Un esperado escrito a mano (`regenerable=False`: el
    de un defecto conocido) nunca se reescribe."""
    ruta = CARPETA_REFERENCIA / f"{nombre}.md"
    if regenerable and os.environ.get(VARIABLE):
        if os.environ.get("CI"):
            pytest.fail(f"{VARIABLE} no se puede usar en la CI")
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(obtenido.encode("utf-8"))
        pytest.skip(f"Referencia reescrita ({ruta.name}): revisa el diff antes de aceptarla")
    assert ruta.is_file(), f"Falta {ruta.name}: se genera con {VARIABLE}=1 y se revisa a mano"
    esperado = ruta.read_bytes().decode("utf-8")
    assert obtenido == esperado


def _convertir(carpeta: Path, datos: bytes) -> Resultado:
    entrada = carpeta / "entrada.pdf"
    entrada.write_bytes(datos)
    return ejecutar_herramienta(pdf_a_markdown, [entrada], carpeta, Opciones())


@pytest.mark.parametrize("nombre", list(CASOS))
def test_la_conversion_da_el_markdown_de_referencia(nombre: str, tmp_path: Path) -> None:
    caso = CASOS[nombre]
    resultado = _convertir(tmp_path, caso.pdf())
    assert resultado.aviso == caso.aviso
    if caso.zip:
        assert resultado.nombre_sugerido == "documento.zip"
        with zipfile.ZipFile(resultado.ruta) as archivo:
            assert frozenset(archivo.namelist()) == caso.entradas_del_zip
    else:
        assert resultado.nombre_sugerido == "documento.md"
    _comparar(nombre, _markdown(resultado))


def pdf_con_enfasis_escrito_en_el_texto() -> bytes:
    """Un párrafo con `_palabra_` y `*palabra*` escritos tal cual en el PDF."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    _texto_html(
        pagina,
        50,
        60,
        ANCHO - 50,
        300,
        "<p>La palabra _cero_ y la palabra *uno* van entre signos en el PDF, sin énfasis.</p>",
    )
    return documento.tobytes()


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Defecto conocido: el texto del PDF con `_palabra_` o `*palabra*` sale sin escapar y "
        "se ve en cursiva (los signos desaparecen). Apuntado en docs/tareas.md."
    ),
)
def test_el_enfasis_escrito_en_el_pdf_sale_escapado(tmp_path: Path) -> None:
    """El esperado (`texto-con-enfasis-literal.md`) está escrito a mano: es lo que debe salir."""
    resultado = _convertir(tmp_path, pdf_con_enfasis_escrito_en_el_texto())
    _comparar("texto-con-enfasis-literal", _markdown(resultado), regenerable=False)


def test_un_pdf_escaneado_entero_no_tiene_markdown_de_referencia(tmp_path: Path) -> None:
    """El único resultado es el error: no hay `.md` esperado ni nada que descargar."""
    entrada = tmp_path / "entrada.pdf"
    entrada.write_bytes(pdf_escaneado_entero())
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(pdf_a_markdown, [entrada], tmp_path, Opciones())
    assert error.value.codigo == "pdf-escaneado"
    assert not (CARPETA_REFERENCIA / "escaneado-entero.md").exists()
    assert {ruta.name for ruta in tmp_path.iterdir()} == {"entrada.pdf"}


def test_no_sobran_esperados_sin_caso() -> None:
    """Cada `.md` de la carpeta es de un caso del corpus (o del defecto conocido)."""
    esperados = {ruta.stem for ruta in CARPETA_REFERENCIA.glob("*.md")}
    assert esperados == set(CASOS) | {"texto-con-enfasis-literal"}


# --- La propia comparación -----------------------------------------------------------------------


@pytest.fixture
def carpeta_falsa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    carpeta = tmp_path / "referencia"
    carpeta.mkdir()
    (carpeta / "caso.md").write_bytes(b"Hola\n")
    monkeypatch.setattr(sys.modules[__name__], "CARPETA_REFERENCIA", carpeta)
    monkeypatch.delenv(VARIABLE, raising=False)
    return carpeta


def test_la_comparacion_es_exacta(carpeta_falsa: Path) -> None:
    _comparar("caso", "Hola\n")
    for distinto in ("Hola", "Hola\n\n", "hola\n", "Hola \n", "Hola\r\n"):
        with pytest.raises(AssertionError):
            _comparar("caso", distinto)
    with pytest.raises(AssertionError, match="Falta"):
        _comparar("otro", "Hola\n")


def test_con_la_variable_reescribe_y_salta(
    carpeta_falsa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "1")
    monkeypatch.delenv("CI", raising=False)
    with pytest.raises(pytest.skip.Exception):
        _comparar("caso", "Nuevo\n")
    assert (carpeta_falsa / "caso.md").read_bytes() == b"Nuevo\n"
    # Un esperado escrito a mano no se reescribe: se compara.
    with pytest.raises(AssertionError):
        _comparar("caso", "Otro\n", regenerable=False)
    assert (carpeta_falsa / "caso.md").read_bytes() == b"Nuevo\n"


def test_con_la_variable_en_la_ci_falla_y_no_reescribe(
    carpeta_falsa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "1")
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception):
        _comparar("caso", "Nuevo\n")
    assert (carpeta_falsa / "caso.md").read_bytes() == b"Hola\n"
