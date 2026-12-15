"""Bordes de la tarea 13 en `pdf-a-markdown`: enlaces de Obsidian, omitir las imágenes y las
opciones mal formadas.

Lo que se intenta romper:
- que un texto del PDF que parezca `![[...]]` o `![](imagenes-xxxxxx/...)` salga activo en
  alguno de los dos modos de enlace (o sin imágenes);
- que `omitir` pinte alguna imagen o deje rastro de ellas con un PDF lleno;
- que unas opciones casi válidas pasen, o que su valor llegue a los registros.

Los PDF se generan aquí con PyMuPDF; ninguno es un documento real.
"""

import io
import logging
import re
import time
import zipfile
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, ejecutar_herramienta
from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown, rapido
from navaja_api.main import crear_app

CONTENIDO = "Zarzaparrilla"
PDF = {"Content-Type": "application/pdf"}
RUTA = "imagenes-abc123/imagen-001.png"
RUTA_JPG = "imagenes-abc123/imagen-002.jpg"
LINEA_IMAGEN = re.compile(r"!\[\]\((imagenes-[a-z0-9]{6}/imagen-\d{3}\.(?:png|jpg))\)")
LINEA_OBSIDIAN = re.compile(r"!\[\[(imagenes-[a-z0-9]{6}/imagen-\d{3}\.(?:png|jpg))\]\]")

# Textos que imitan las líneas de imagen propias (con una carpeta que no es la de la conversión,
# porque el id al azar no se puede adivinar) y otras formas de Obsidian.
PARECIDAS = [
    f"![]({RUTA})",
    f"![[{RUTA}]]",
    "![](imagenes-zzzzzz/imagen-001.png)",
    "![[imagenes-zzzzzz/imagen-001.png]]",
    f"![[{RUTA}|100]]",
    f"![[{RUTA}#x]]",
    "![[nota secreta]]",
    "[[nota secreta]]",
    "![[imagenes-abc123/imagen-001.png]] y ![](imagenes-abc123/imagen-001.png)",
    "!![[doble]]",
    "\\![[barra]]",
    "![x](https://ejemplo.invalid/x.png)",
    "![](data:image/png;base64,AAAA)",
]


@pytest.fixture(scope="module", autouse=True)
def _motor_cargado() -> None:
    """La primera carga del modelo tarda: una vez antes de las pruebas del módulo."""
    rapido._cargar_motor()


def _pixmap(ancho: int = 240, alto: int = 180, tono: int = 0) -> pymupdf.Pixmap:
    """Imagen RGB con rayas (no de un solo color); `tono` la hace distinta de las demás."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, ancho, alto), False)
    pix.set_rect(pix.irect, (200, (30 + tono * 7) % 256, 30))
    for x in range(0, ancho, 12):
        pix.set_rect(pymupdf.IRect(x, 0, x + 6, alto), (30, 30, (200 + tono * 13) % 256))
    return pix


def _pdf_con_parecidas() -> bytes:
    """Una página con todas las `PARECIDAS` como texto y dos imágenes de verdad."""
    documento = pymupdf.open()
    hoja = documento.new_page()
    hoja.insert_htmlbox(pymupdf.Rect(50, 50, 545, 110), f"<h1>Parecidas</h1><p>{CONTENIDO}</p>")
    y = 130
    for cadena in PARECIDAS:
        hoja.insert_text((60, y), cadena, fontsize=10)
        y += 16
    hoja.insert_image(pymupdf.Rect(60, 500, 280, 665), pixmap=_pixmap())
    hoja.insert_image(pymupdf.Rect(320, 500, 540, 665), pixmap=_pixmap(300, 200, tono=5))
    return documento.tobytes()


def _pdf_lleno_de_imagenes(paginas: int, por_pagina: int) -> bytes:
    """Texto y una rejilla de imágenes distintas en cada página."""
    documento = pymupdf.open()
    tono = 0
    for numero in range(paginas):
        hoja = documento.new_page()
        hoja.insert_htmlbox(
            pymupdf.Rect(50, 30, 545, 80), f"<h2>Hoja {numero + 1}</h2><p>{CONTENIDO}</p>"
        )
        columnas = 5
        for i in range(por_pagina):
            x = 50 + (i % columnas) * 100
            y = 100 + (i // columnas) * 90
            tono += 1
            hoja.insert_image(pymupdf.Rect(x, y, x + 90, y + 80), pixmap=_pixmap(120, 100, tono))
    return documento.tobytes()


def _convertir(carpeta: Path, datos: bytes, opciones: Any) -> Resultado:
    entrada = carpeta / "entrada.pdf"
    entrada.write_bytes(datos)
    return ejecutar_herramienta(pdf_a_markdown, [entrada], carpeta, opciones)


def _markdown(resultado: Resultado) -> tuple[str, set[str]]:
    """El `.md` y los nombres de las imágenes, sea `.md` o `.zip`."""
    if resultado.tipo_mime == "text/markdown":
        return resultado.ruta.read_text(encoding="utf-8"), set()
    with zipfile.ZipFile(resultado.ruta) as archivo:
        nombres = set(archivo.namelist())
        return archivo.read("documento.md").decode("utf-8"), nombres - {"documento.md"}


def _sin_marcado_activo(texto: str, propias: frozenset[str]) -> None:
    """Fuera de las líneas de imagen propias, todo `[` va escapado (con un número impar de barras
    delante) y no queda ningún `<` salvo las etiquetas permitidas."""
    for linea in texto.splitlines():
        if linea in propias:
            continue
        assert "<" not in rapido._ETIQUETA_PERMITIDA.sub("", linea), linea
        for corchete in re.finditer(r"\[", linea):
            antes = linea[: corchete.start()]
            barras = len(antes) - len(antes.rstrip("\\"))
            assert barras % 2 == 1, linea


# --- La limpieza, línea a línea ------------------------------------------------------------------


@pytest.mark.parametrize("enlaces", ["estandar", "obsidian"])
@pytest.mark.parametrize(
    "linea",
    [
        f"![[{RUTA}]]",
        f" ![]({RUTA})",
        f"![]({RUTA}) ",
        f"![]({RUTA})x",
        f"![]( {RUTA})",
        f"![](<{RUTA}>)",
        f"![x]({RUTA})",
        f'![]({RUTA} "t")',
        f"![[{RUTA}|100]]",
        f"- ![]({RUTA})",
        f"> ![]({RUTA})",
        f"![]({RUTA})<br>",
        f"![]({RUTA.upper()})",
        f"![]({RUTA}​)",
        f"​![]({RUTA})",
        f"![]({RUTA})![]({RUTA})",
        "![](imagenes-zzzzzz/imagen-001.png)",
        "![[imagenes-zzzzzz/imagen-001.png]]",
    ],
)
def test_solo_la_linea_exacta_de_una_ruta_propia_queda_activa(linea: str, enlaces: str) -> None:
    texto = rapido._limpiar_markdown(
        f"![]({RUTA})\n{linea}\n![]({RUTA_JPG})", {RUTA, RUTA_JPG}, enlaces
    ).decode("utf-8")
    propias = (
        frozenset({f"![[{RUTA}]]", f"![[{RUTA_JPG}]]"})
        if enlaces == "obsidian"
        else frozenset({f"![]({RUTA})", f"![]({RUTA_JPG})"})
    )
    lineas = texto.splitlines()
    assert lineas[0] in propias
    assert lineas[-1] in propias
    # La del medio, venga como venga, sale escapada.
    assert len(lineas) == 3
    assert lineas[1] not in propias
    _sin_marcado_activo(texto, propias)


@pytest.mark.parametrize("enlaces", ["estandar", "obsidian"])
def test_sin_rutas_propias_ninguna_linea_de_imagen_queda_activa(enlaces: str) -> None:
    """Con la opción `omitir` no hay rutas: ni la línea que escribiría PyMuPDF4LLM sale activa."""
    texto = rapido._limpiar_markdown("\n".join(PARECIDAS), (), enlaces).decode("utf-8")
    _sin_marcado_activo(texto, frozenset())
    assert "![" not in texto


@pytest.mark.parametrize("enlaces", ["estandar", "obsidian"])
def test_una_ruta_propia_en_codigo_en_linea_no_sale_como_imagen(enlaces: str) -> None:
    codigo = f"{rapido._CODIGO}![[{RUTA}]]{rapido._FIN_CODIGO}"
    texto = rapido._limpiar_markdown(f"Ver {codigo} aquí", {RUTA}, enlaces).decode("utf-8")
    assert texto == f"Ver `![[{RUTA}]]` aquí\n"


@pytest.mark.parametrize("enlaces", ["estandar", "obsidian"])
def test_las_marcas_de_texto_de_imagen_no_activan_una_linea_ajena(enlaces: str) -> None:
    """Las marcas `<!-- Start of picture text -->` se quitan antes de comparar la línea: con una
    ruta que no es propia, lo que queda sigue escapado."""
    texto = rapido._limpiar_markdown(
        "<!-- Start of picture text -->![](imagenes-zzzzzz/imagen-001.png)"
        "<!-- End of picture text -->",
        {RUTA},
        enlaces,
    ).decode("utf-8")
    assert texto == "!\\[](imagenes-zzzzzz/imagen-001.png)\n"


# --- De punta a punta con PDF --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("enlaces", "imagenes"),
    [
        ("estandar", "incluir"),
        ("obsidian", "incluir"),
        ("estandar", "omitir"),
        ("obsidian", "omitir"),
    ],
)
def test_el_texto_parecido_a_un_enlace_de_imagen_sale_escapado(
    tmp_path: Path, enlaces: str, imagenes: str
) -> None:
    resultado = _convertir(
        tmp_path, _pdf_con_parecidas(), {"enlaces": enlaces, "imagenes": imagenes}
    )
    texto, nombres = _markdown(resultado)
    assert CONTENIDO in texto
    if imagenes == "omitir":
        assert resultado.tipo_mime == "text/markdown"
        assert nombres == set()
        propias: frozenset[str] = frozenset()
    else:
        assert resultado.tipo_mime == "application/zip"
        assert len(nombres) == 2
        patron = LINEA_OBSIDIAN if enlaces == "obsidian" else LINEA_IMAGEN
        rutas = {m.group(1) for linea in texto.splitlines() if (m := patron.fullmatch(linea))}
        propias = frozenset(linea for linea in texto.splitlines() if patron.fullmatch(linea))
        # Las líneas activas son exactamente las de las imágenes del `.zip`.
        assert rutas == nombres
    _sin_marcado_activo(texto, propias)
    assert texto.count("![") == len(propias)
    # Las parecidas siguen ahí, escapadas.
    assert "\\[\\[nota secreta]]" in texto


def test_con_obsidian_cada_imagen_del_zip_tiene_su_enlace_tambien_repetida_o_girada(
    tmp_path: Path,
) -> None:
    """Un logotipo en tres páginas (una imagen, tres enlaces), una página girada y otra imagen
    distinta: cada imagen del `.zip` sale como `![[...]]` en su propia línea, y ninguna como
    enlace estándar."""
    documento = pymupdf.open()
    for numero in range(3):
        hoja = documento.new_page()
        hoja.insert_htmlbox(
            pymupdf.Rect(50, 50, 545, 120), f"<h1>Hoja {numero + 1}</h1><p>{CONTENIDO}</p>"
        )
        hoja.insert_image(pymupdf.Rect(100, 500, 400, 725), pixmap=_pixmap())
    girada = documento.new_page()
    girada.insert_htmlbox(pymupdf.Rect(50, 50, 545, 120), f"<h1>Girada</h1><p>{CONTENIDO}</p>")
    girada.insert_image(pymupdf.Rect(100, 300, 400, 525), pixmap=_pixmap(300, 200, tono=9))
    girada.set_rotation(90)
    resultado = _convertir(tmp_path, documento.tobytes(), Opciones(enlaces="obsidian"))
    texto, nombres = _markdown(resultado)
    lineas = texto.splitlines()
    enlazadas = [m.group(1) for linea in lineas if (m := LINEA_OBSIDIAN.fullmatch(linea))]
    assert set(enlazadas) == nombres
    assert len(nombres) == 2
    assert sorted(enlazadas.count(nombre) for nombre in nombres) == [1, 3]
    assert "![](" not in texto


def test_omitir_con_un_pdf_lleno_de_imagenes_no_pinta_ninguna(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Más imágenes que el tope (200): sin pintar ninguna, sin aviso y sin rastro de ellas."""
    pintadas: list[int] = []
    pintar = rapido._pintar

    def pintar_y_contar(*argumentos: Any) -> bytes | None:
        pintadas.append(1)
        return pintar(*argumentos)

    monkeypatch.setattr(rapido, "_pintar", pintar_y_contar)
    datos = _pdf_lleno_de_imagenes(paginas=6, por_pagina=40)
    inicio = time.monotonic()
    resultado = _convertir(tmp_path, datos, Opciones(imagenes="omitir", enlaces="obsidian"))
    duracion = time.monotonic() - inicio
    assert (resultado.tipo_mime, resultado.nombre_sugerido, resultado.aviso) == (
        "text/markdown",
        "documento.md",
        None,
    )
    assert pintadas == []
    assert {p.name for p in tmp_path.iterdir()} == {"entrada.pdf", "documento.md"}
    texto = resultado.ruta.read_text(encoding="utf-8")
    assert texto.count(CONTENIDO) == 6
    assert "![" not in texto
    assert "imagenes-" not in texto
    assert "picture" not in texto.lower()
    assert duracion < 120, duracion


def test_omitir_con_una_imagen_que_no_se_podria_pintar_no_falla(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_pintar(*_: Any) -> bytes | None:
        raise MemoryError

    monkeypatch.setattr(rapido, "_pintar", no_pintar)
    resultado = _convertir(tmp_path, _pdf_con_parecidas(), Opciones(imagenes="omitir"))
    assert (resultado.tipo_mime, resultado.aviso) == ("text/markdown", None)


# --- Opciones mal formadas -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "opciones",
    [
        {"enlaces": "obsidian "},
        {"enlaces": " estandar"},
        {"enlaces": "estándar"},
        {"enlaces": "OBSIDIAN"},
        {"enlaces": ""},
        {"enlaces": ["obsidian"]},
        {"enlaces": {"valor": "obsidian"}},
        {"enlaces": b"obsidian"},
        {"enlaces": 0},
        {"imagenes": "OMITIR"},
        {"imagenes": "omitir\u0000"},
        {"imagenes": True},
        {"imagenes": None},
        {"imagenes": "incluir", "Imagenes": "omitir"},
        {"enlaces": "obsidian", "imagenes": "omitir", "modo": "rapido"},
        {"enlaces​": "obsidian"},
    ],
    ids=repr,
)
def test_opciones_casi_validas_dan_opciones_no_validas(
    tmp_path: Path, opciones: dict[str, object]
) -> None:
    entrada = tmp_path / "entrada.pdf"
    entrada.write_bytes(_pdf_lleno_de_imagenes(paginas=1, por_pagina=1))
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(pdf_a_markdown, [entrada], tmp_path, opciones)
    assert error.value.codigo == "opciones-no-validas"
    assert {p.name for p in tmp_path.iterdir()} == {"entrada.pdf"}


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, Any]:
    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _registros(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(
        f"{r.name} {r.getMessage()}"
        for r in caplog.records
        if not r.name.startswith(("httpx2", "httpcore2"))
    )


@pytest.mark.parametrize(
    "cabecera",
    [
        '{"enlaces": "wikilinks-muy-concretos"}',
        '{"imagenes": "omitir-muy-concreto"}',
        '{"enlaces": ["obsidian"]}',
        '{"enlaces": "obsidian", "extra-muy-concreto": 1}',
    ],
)
def test_por_la_api_unas_opciones_mal_formadas_acaban_en_error_sin_registrarlas(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, cabecera: str
) -> None:
    base = tmp_path / "base"
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(Config(carpeta_trabajos=base))) as c:
        respuesta = c.post(
            "/api/trabajos",
            params={"herramienta": "pdf-a-markdown"},
            content=_pdf_lleno_de_imagenes(paginas=1, por_pagina=1),
            headers={**PDF, "X-Navaja-Opciones": cabecera},
        )
        assert respuesta.status_code == 202
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(c, id_trabajo)
        assert (estado["estado"], estado["codigo"]) == ("error", "opciones-no-validas")
        assert not (base / id_trabajo).exists()
    registros = _registros(caplog)
    assert "muy-concret" not in registros
    assert "obsidian" not in registros
    assert id_trabajo not in registros


def test_por_la_api_con_obsidian_no_registra_opciones_ni_la_carpeta_y_borra_al_descargar(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    base = tmp_path / "base"
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(Config(carpeta_trabajos=base))) as c:
        respuesta = c.post(
            "/api/trabajos",
            params={"herramienta": "pdf-a-markdown"},
            content=_pdf_con_parecidas(),
            headers={**PDF, "X-Navaja-Opciones": '{"enlaces": "obsidian", "imagenes": "incluir"}'},
        )
        assert respuesta.status_code == 202
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(c, id_trabajo)
        assert estado["estado"] == "terminado", estado
        descarga = c.get(f"/api/trabajos/{id_trabajo}/resultado")
        assert descarga.status_code == 200
        assert descarga.headers["content-type"].split(";")[0] == "application/zip"
        assert 'filename="documento.zip"' in descarga.headers["content-disposition"]
        assert not (base / id_trabajo).exists()
    with zipfile.ZipFile(io.BytesIO(descarga.content)) as archivo:
        carpetas = {n.split("/")[0] for n in archivo.namelist() if "/" in n}
        texto = archivo.read("documento.md").decode("utf-8")
    assert len(carpetas) == 1
    carpeta = carpetas.pop()
    assert f"![[{carpeta}/imagen-001.png]]" in texto.splitlines()
    salida, errores = capfd.readouterr()
    registros = _registros(caplog) + salida + errores
    for prohibido in ("obsidian", "incluir", carpeta, id_trabajo, CONTENIDO, str(base)):
        assert prohibido not in registros, prohibido
    assert "herramienta=pdf-a-markdown" in registros
