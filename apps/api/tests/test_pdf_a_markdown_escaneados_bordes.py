"""Bordes de la detección de PDF escaneados de `pdf-a-markdown`: escaneados que no se parecen al
caso típico (en mosaico, con las cajas de la página desplazadas, con la imagen dentro de un Form
XObject o en línea, con matrices raras), PDF que pueden ser costosos de mirar y lo que el aviso y
el error no deben dejar escrito.

Las pruebas con `xfail(strict=True)` serían defectos reales de la clasificación que no se han
arreglado: cuando se arreglen, la prueba pasará y obligará a quitar la marca.
"""

import re
import time
import zlib
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from navaja_api.herramientas.contrato import ErrorHerramienta
from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown
from navaja_api.herramientas.pdf_a_markdown.rapido import MAXIMO_IMAGENES_A_MEDIAS

pytestmark = pytest.mark.usefixtures("motor_cargado")

ANCHO, ALTO = 595.0, 842.0
CONTENIDO = "Zarzaparrilla"


# --- PDF de prueba -----------------------------------------------------------------------------


def _pagina_con_tiras(
    escaneados: Any, documento: pymupdf.Document, tiras: int, semilla: int = 0
) -> None:
    """Una página que es una sola imagen cortada en `tiras` franjas horizontales (como la dejan
    algunos escáneres y conversores), todas con el mismo objeto de imagen."""
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    alto = ALTO / tiras
    xref = pagina.insert_image(
        pymupdf.Rect(0, 0, ANCHO, alto), pixmap=escaneados.imagen(semilla), keep_proportion=False
    )
    for indice in range(1, tiras):
        pagina.insert_image(
            pymupdf.Rect(0, indice * alto, ANCHO, (indice + 1) * alto),
            xref=xref,
            keep_proportion=False,
        )


def _pdf_con_la_imagen_colocada(
    escaneados: Any,
    matriz: str,
    *,
    mediabox: tuple[float, float, float, float] = (0, 0, ANCHO, ALTO),
    cropbox: tuple[float, float, float, float] | None = None,
    giro: int = 0,
) -> bytes:
    """Una página con una imagen colocada con `matriz` (el `cm` del PDF, en coordenadas de la
    página sin girar) y las cajas y el giro que se pidan, escritos tal cual en el PDF."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pymupdf.Rect(0, 0, 10, 10), pixmap=escaneados.imagen())
    pagina.clean_contents()
    contenido = pagina.get_contents()[0]
    nombre = re.search(r"/(\S+) Do", documento.xref_stream(contenido).decode("latin-1"))
    assert nombre is not None
    documento.update_stream(contenido, f"q {matriz} cm /{nombre.group(1)} Do Q\n".encode())
    documento.xref_set_key(pagina.xref, "MediaBox", "[{} {} {} {}]".format(*mediabox))
    if cropbox is not None:
        documento.xref_set_key(pagina.xref, "CropBox", "[{} {} {} {}]".format(*cropbox))
    if giro:
        documento.xref_set_key(pagina.xref, "Rotate", str(giro))
    return documento.tobytes()


# --- Escaneados en mosaico ---------------------------------------------------------------------


@pytest.mark.parametrize("tiras", [2, 16, 30, 40, 100, 500])
def test_una_pagina_en_tiras_es_un_escaneado_sean_las_que_sean(tiras: int, escaneados: Any) -> None:
    """La unión es exacta con todas las cajas, no solo con las mayores."""
    documento = pymupdf.open()
    _pagina_con_tiras(escaneados, documento, tiras)
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


def test_las_tiras_que_no_llegan_a_la_mitad_no_son_un_escaneado(escaneados: Any) -> None:
    """Muchas tiras, pero con huecos: el 40 % de la página."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    xref = pagina.insert_image(
        pymupdf.Rect(0, 0, ANCHO, 1), pixmap=escaneados.imagen(), keep_proportion=False
    )
    for indice in range(100):
        # 100 franjas iguales, de las que se dibujan 2 de cada 5: el 40 % de la página.
        if indice % 5 >= 2:
            continue
        pagina.insert_image(
            pymupdf.Rect(0, indice * ALTO / 100, ANCHO, (indice + 1) * ALTO / 100),
            xref=xref,
            keep_proportion=False,
        )
    assert escaneados.clasificar(documento.tobytes()) == (0, 0)


def test_un_escaneado_en_cuarenta_tiras_falla_como_escaneado(
    tmp_path: Path, escaneados: Any
) -> None:
    documento = pymupdf.open()
    for semilla in range(3):
        _pagina_con_tiras(escaneados, documento, 40, semilla)
    with pytest.raises(ErrorHerramienta) as error:
        escaneados.convertir(tmp_path, documento.tobytes())
    assert error.value.codigo == "pdf-escaneado"


def test_la_union_de_500_tiras_cuesta_poco(escaneados: Any) -> None:
    documento = pymupdf.open()
    _pagina_con_tiras(escaneados, documento, 500)
    datos = documento.tobytes()
    inicio = time.monotonic()
    assert escaneados.clasificar(datos) == (0, 1)
    assert time.monotonic() - inicio < 5


# --- Cajas, giro y matrices --------------------------------------------------------------------

_COMO_LA_PAGINA = f"{ANCHO} 0 0 {ALTO}"


@pytest.mark.parametrize("giro", [0, 90, 180, 270])
@pytest.mark.parametrize(
    ("nombre", "mediabox", "matriz"),
    [
        (
            "mediabox-desplazado",
            (1000, 1000, 1000 + ANCHO, 1000 + ALTO),
            f"{_COMO_LA_PAGINA} 1000 1000",
        ),
        (
            "mediabox-negativo",
            (-300, -400, -300 + ANCHO, -400 + ALTO),
            f"{_COMO_LA_PAGINA} -300 -400",
        ),
        ("mediabox-invertido", (ANCHO, ALTO, 0, 0), f"{_COMO_LA_PAGINA} 0 0"),
    ],
)
def test_un_escaneado_con_el_mediabox_fuera_del_origen_se_reconoce(
    nombre: str,
    mediabox: tuple[float, float, float, float],
    matriz: str,
    giro: int,
    escaneados: Any,
) -> None:
    datos = _pdf_con_la_imagen_colocada(escaneados, matriz, mediabox=mediabox, giro=giro)
    assert escaneados.clasificar(datos) == (0, 1), nombre


@pytest.mark.parametrize("giro", [0, 90, 180, 270])
def test_la_imagen_que_llena_el_cropbox_es_un_escaneado_y_la_de_fuera_no(
    giro: int, escaneados: Any
) -> None:
    caja = (100.0, 100.0, 400.0, 500.0)
    dentro = _pdf_con_la_imagen_colocada(escaneados, "300 0 0 400 100 100", cropbox=caja, giro=giro)
    assert escaneados.clasificar(dentro) == (0, 1)
    # La imagen está en la parte de la página que el CropBox deja fuera.
    fuera = _pdf_con_la_imagen_colocada(escaneados, "80 0 0 80 0 600", cropbox=caja, giro=giro)
    assert escaneados.clasificar(fuera) == (0, 0)


@pytest.mark.parametrize(
    ("nombre", "matriz", "escaneada"),
    [
        ("espejo-horizontal", f"{-ANCHO} 0 0 {ALTO} {ANCHO} 0", True),
        ("espejo-vertical", f"{ANCHO} 0 0 {-ALTO} 0 {ALTO}", True),
        ("sesgada", f"{ANCHO} 0 {ANCHO / 2} {ALTO} 0 0", True),
        (
            "girada-45",
            f"{ANCHO * 0.7} {ANCHO * 0.7} {-ALTO * 0.7} {ALTO * 0.7} {ANCHO / 2} 0",
            True,
        ),
        ("escala-negativa-fuera-de-la-pagina", f"{-ANCHO} 0 0 {-ALTO} 0 0", False),
        ("a-la-derecha-de-la-pagina", f"{ANCHO} 0 0 {ALTO} {ANCHO + 10} 0", False),
        ("matriz-de-ceros", "0 0 0 0 0 0", False),
        # Se ve como una línea (determinante cero) aunque su caja envolvente sea la página.
        ("degenerada-diagonal", f"{ANCHO} {ALTO} {ANCHO} {ALTO} 0 0", False),
        ("casi-singular", f"{ANCHO} {ALTO} {ANCHO} {ALTO * (1 + 1e-9)} 0 0", False),
        ("casi-singular-contraria", f"{ANCHO} {-ALTO} {ANCHO} {-ALTO} 0 {ALTO}", False),
        ("diminuta", "10 0 0 10 100 100", False),
    ],
)
def test_matrices_raras(nombre: str, matriz: str, escaneada: bool, escaneados: Any) -> None:
    datos = _pdf_con_la_imagen_colocada(escaneados, matriz)
    assert escaneados.clasificar(datos) == ((0, 1) if escaneada else (0, 0)), nombre


def test_una_imagen_dentro_de_un_form_xobject_cuenta(escaneados: Any) -> None:
    origen = pymupdf.open()
    hoja = origen.new_page(width=ANCHO, height=ALTO)
    hoja.insert_image(hoja.rect, pixmap=escaneados.imagen(), keep_proportion=False)
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.show_pdf_page(pagina.rect, origen, 0)
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


def test_una_imagen_en_linea_cuenta(escaneados: Any) -> None:
    """`BI ... EI` dentro del contenido de la página, sin objeto de imagen aparte."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_text((1, 1), " ")
    pagina.clean_contents()
    datos = bytes([200]) * (64 * 64)
    contenido = (
        b"q %d 0 0 %d 0 0 cm BI /W 64 /H 64 /CS /G /BPC 8 ID " % (int(ANCHO), int(ALTO))
        + datos
        + b" EI Q\n"
    )
    documento.update_stream(pagina.get_contents()[0], contenido)
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


# --- Texto que no cuenta, o que sí -------------------------------------------------------------


def _escaneado_con_texto(escaneados: Any, texto: str, **opciones: object) -> bytes:
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pagina.rect, pixmap=escaneados.imagen(), keep_proportion=False)
    pagina.insert_text((60, 100), texto, fontsize=12, **opciones)  # type: ignore[arg-type]
    return documento.tobytes()


def test_el_texto_fuera_de_la_pagina_no_cuenta(escaneados: Any) -> None:
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pagina.rect, pixmap=escaneados.imagen(), keep_proportion=False)
    pagina.insert_text((-3000, 100), "Texto muy lejos a la izquierda de la página", fontsize=12)
    pagina.insert_text((ANCHO + 500, 100), "Texto muy lejos a la derecha de la página", fontsize=12)
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


ESPACIOS = [" " * 200, chr(0xA0) * 60, (" " + chr(0xA0)) * 40]


@pytest.mark.parametrize("espacios", ESPACIOS)
def test_un_texto_solo_de_espacios_de_cualquier_tipo_no_cuenta(
    espacios: str, escaneados: Any
) -> None:
    assert escaneados.clasificar(_escaneado_con_texto(escaneados, espacios)) == (0, 1)


def test_el_texto_blanco_sobre_la_imagen_cuenta_como_texto(escaneados: Any) -> None:
    """Se extrae igual que cualquier texto, así que la página tiene texto (como el OCR oculto)."""
    datos = _escaneado_con_texto(escaneados, "Texto blanco sobre un fondo claro", color=(1, 1, 1))
    assert escaneados.clasificar(datos) == (1, 0)


def test_el_texto_de_una_capa_de_ocr_invisible_largo_hace_que_se_convierta(
    tmp_path: Path, escaneados: Any
) -> None:
    resultado = escaneados.convertir(
        tmp_path, _escaneado_con_texto(escaneados, f"Cláusula primera {CONTENIDO}", render_mode=3)
    )
    assert resultado.aviso is None
    assert CONTENIDO in resultado.ruta.read_text(encoding="utf-8")


# --- Mezclas de páginas ------------------------------------------------------------------------


def test_las_paginas_en_blanco_no_cambian_el_veredicto(escaneados: Any) -> None:
    solo_escaneadas = pymupdf.open()
    solo_escaneadas.new_page()
    escaneados.hoja(solo_escaneadas)
    solo_escaneadas.new_page()
    assert escaneados.clasificar(solo_escaneadas.tobytes()) == (0, 1)
    mixto = pymupdf.open()
    mixto.new_page()
    escaneados.hoja_de_texto(mixto)
    escaneados.hoja(mixto)
    mixto.new_page()
    assert escaneados.clasificar(mixto.tobytes()) == (1, 1)


def test_un_documento_con_texto_y_una_escaneada_deja_solo_el_markdown(
    tmp_path: Path, escaneados: Any
) -> None:
    """Con aviso, la carpeta del trabajo solo lleva la entrada y el resultado (ni `.motor` ni
    parciales)."""
    documento = pymupdf.open()
    escaneados.hoja_de_texto(documento)
    escaneados.hoja(documento)
    resultado = escaneados.convertir(tmp_path, documento.tobytes(), Opciones(imagenes="omitir"))
    assert resultado.aviso == "paginas-escaneadas"
    assert escaneados.archivos(tmp_path) == {"entrada.pdf", resultado.ruta.name}
    assert [ruta.name for ruta in tmp_path.iterdir() if ruta.is_dir()] == []


def test_un_escaneado_con_pie_corto_de_verdad_sigue_siendo_un_escaneado(
    tmp_path: Path, escaneados: Any
) -> None:
    documento = pymupdf.open()
    for semilla in range(3):
        pagina = documento.new_page(width=ANCHO, height=ALTO)
        pagina.insert_image(pagina.rect, pixmap=escaneados.imagen(semilla), keep_proportion=False)
        pagina.insert_text((ANCHO / 2, ALTO - 30), f"pág. {semilla + 1}", fontsize=9)
    with pytest.raises(ErrorHerramienta) as error:
        escaneados.convertir(tmp_path, documento.tobytes())
    assert error.value.codigo == "pdf-escaneado"


def _escaneados_con_sellos(escaneados: Any, sellos: list[str | list[str] | None]) -> bytes:
    """Una página escaneada por cada elemento de `sellos`, con esas líneas de texto abajo (o sin
    texto)."""
    documento = pymupdf.open()
    for semilla, sello in enumerate(sellos):
        pagina = escaneados.hoja(documento, semilla)
        for linea, texto in enumerate([sello] if isinstance(sello, str) else sello or []):
            pagina.insert_text((60, ALTO - 60 + 14 * linea), texto, fontsize=8)
    return documento.tobytes()


SELLO = "Expediente 2023/4411 - página {} de 40"


def test_un_escaneado_con_un_sello_largo_en_cada_pagina_falla_como_escaneado(
    tmp_path: Path, escaneados: Any
) -> None:
    datos = _escaneados_con_sellos(escaneados, [SELLO.format(n) for n in (3, 4, 5)])
    assert escaneados.clasificar(datos) == (0, 3)
    with pytest.raises(ErrorHerramienta) as error:
        escaneados.convertir(tmp_path, datos)
    assert error.value.codigo == "pdf-escaneado"


def test_el_sello_de_dos_paginas_basta_para_ignorarlo(escaneados: Any) -> None:
    datos = _escaneados_con_sellos(escaneados, [SELLO.format(1), SELLO.format(2)])
    assert escaneados.clasificar(datos) == (0, 2)


def test_un_sello_en_las_paginas_escaneadas_de_un_documento_con_texto_da_el_aviso(
    tmp_path: Path, escaneados: Any
) -> None:
    documento = pymupdf.open()
    escaneados.hoja_de_texto(documento)
    for semilla in range(2):
        pagina = escaneados.hoja(documento, semilla)
        pagina.insert_text((60, ALTO - 30), "Escaneado con CamScanner", fontsize=8)
    datos = documento.tobytes()
    assert escaneados.clasificar(datos) == (1, 2)
    assert escaneados.convertir(tmp_path, datos).aviso == "paginas-escaneadas"


def test_una_sola_pagina_con_un_sello_largo_cuenta_como_pagina_con_texto(
    escaneados: Any,
) -> None:
    """No hay otra página con la que compararlo: queda dicho en el docstring del módulo."""
    assert escaneados.clasificar(_escaneados_con_sellos(escaneados, [SELLO.format(1)])) == (1, 0)


def test_el_texto_propio_de_cada_pagina_cuenta_aunque_haya_sello(escaneados: Any) -> None:
    datos = _escaneados_con_sellos(
        escaneados,
        [[SELLO.format(1), "Cláusula primera: objeto del contrato"], SELLO.format(2)],
    )
    # La primera tiene texto propio (más de 20 caracteres); la segunda, solo el sello.
    assert escaneados.clasificar(datos) == (1, 1)


def _paginas_con_imagen_y_sello(
    escaneados: Any, rects: list[tuple[float, float, float, float]], sello: str = SELLO
) -> bytes:
    """Una página por cada rectángulo (la imagen que lo llena), todas con el mismo sello abajo
    (sus cifras cambian de una a otra)."""
    documento = pymupdf.open()
    for numero, rect in enumerate(rects):
        pagina = documento.new_page(width=ANCHO, height=ALTO)
        pagina.insert_image(
            pymupdf.Rect(*rect), pixmap=escaneados.imagen(numero), keep_proportion=False
        )
        pagina.insert_text((60, ALTO - 20), sello.format(numero + 1), fontsize=8)
    return documento.tobytes()


def _con_margen(margen: float) -> tuple[float, float, float, float]:
    return (margen, margen, ANCHO - margen, ALTO - margen)


@pytest.mark.parametrize("margen_cm", [0, 0.5, 1, 1.5])
def test_un_escaneado_con_margenes_y_sello_sigue_siendo_un_escaneado(
    margen_cm: float, tmp_path: Path, escaneados: Any
) -> None:
    """Un escaneado A4 con márgenes de hasta 1,5 cm cubre el 77 % de la página: pasa."""
    margen = margen_cm * 72 / 2.54
    datos = _paginas_con_imagen_y_sello(escaneados, [_con_margen(margen)] * 3)
    assert escaneados.clasificar(datos) == (0, 3)
    with pytest.raises(ErrorHerramienta) as error:
        escaneados.convertir(tmp_path, datos)
    assert error.value.codigo == "pdf-escaneado"


def test_el_borde_de_la_fraccion_que_descuenta_los_sellos(escaneados: Any) -> None:
    """Con la imagen de ancho completo, cubre justo su altura: por encima de 0,75 el sello se
    descuenta (escaneadas) y por debajo no (páginas con el texto del sello)."""
    por_encima = [(0.0, 0.0, ANCHO, ALTO * 0.76)] * 2
    por_debajo = [(0.0, 0.0, ANCHO, ALTO * 0.74)] * 2
    assert escaneados.clasificar(_paginas_con_imagen_y_sello(escaneados, por_encima)) == (0, 2)
    assert escaneados.clasificar(_paginas_con_imagen_y_sello(escaneados, por_debajo)) == (2, 0)


def test_una_pagina_que_no_esta_casi_entera_no_descuenta_el_sello(escaneados: Any) -> None:
    """Dos páginas casi enteras y una a medias con el mismo sello: la tercera cuenta con texto."""
    rects = [_con_margen(0), _con_margen(0), (0.0, 0.0, ANCHO, ALTO * 0.6)]
    assert escaneados.clasificar(_paginas_con_imagen_y_sello(escaneados, rects)) == (1, 2)


def _pagina_con_capas(escaneados: Any, tiras: int, cobertura: float) -> bytes:
    """Una página de `tiras` imágenes distintas, una sobre otra, que cubren `cobertura` de ella."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    alto = ALTO * cobertura / tiras
    for numero in range(tiras):
        rect = pymupdf.Rect(0, numero * alto, ANCHO, (numero + 1) * alto)
        pagina.insert_image(rect, pixmap=escaneados.imagen(numero), keep_proportion=False)
    return documento.tobytes()


@pytest.mark.parametrize(
    ("tiras", "cobertura", "esperado"),
    [
        (MAXIMO_IMAGENES_A_MEDIAS, 0.6, (0, 1)),
        (MAXIMO_IMAGENES_A_MEDIAS + 1, 0.6, (0, 0)),
        (MAXIMO_IMAGENES_A_MEDIAS + 1, 0.9, (0, 1)),
        (24, 0.9, (0, 1)),
        (24, 0.6, (0, 0)),
    ],
)
def test_pocas_imagenes_a_medias_son_un_escaneado_y_muchas_no(
    tiras: int, cobertura: float, esperado: tuple[int, int], escaneados: Any
) -> None:
    """Por debajo de `FRACCION_ESCANEADA_CON_SELLO` solo cuenta como escaneado una página con
    pocas imágenes; por encima, sean las que sean."""
    datos = _pagina_con_capas(escaneados, tiras, cobertura)
    assert escaneados.clasificar(datos) == esperado


def test_un_album_con_un_pie_repetido_no_da_error(tmp_path: Path, escaneados: Any) -> None:
    """Seis páginas con una foto que tapa más de la mitad y el mismo pie (más de 20 caracteres,
    con cifras que cambian): antes de esta regla salía el Markdown, y sale."""
    fotos = [(0.0, 0.0, ANCHO, ALTO * 0.57)] * 6
    datos = _paginas_con_imagen_y_sello(escaneados, fotos, "Álbum familiar 2024 — página {}")
    assert escaneados.clasificar(datos) == (6, 0)
    resultado = escaneados.convertir(tmp_path, datos, Opciones(imagenes="omitir"))
    assert resultado.aviso is None
    assert "Álbum familiar" in escaneados.markdown(resultado)


def test_un_sello_que_no_esta_en_todas_las_paginas_cubiertas_cuenta(escaneados: Any) -> None:
    """Solo se ignora lo que se repite en todas las páginas cubiertas por imágenes."""
    datos = _escaneados_con_sellos(escaneados, [SELLO.format(1), SELLO.format(2), None])
    assert escaneados.clasificar(datos) == (2, 1)


def test_un_sello_distinto_en_cada_pagina_cuenta(escaneados: Any) -> None:
    datos = _escaneados_con_sellos(
        escaneados, ["Expediente de la finca norte", "Expediente de la finca sur"]
    )
    assert escaneados.clasificar(datos) == (2, 0)


# --- Coste -------------------------------------------------------------------------------------


def test_un_escaneado_de_150_paginas_falla_enseguida_y_sin_pasar_por_el_modelo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaneados: Any
) -> None:
    from pymupdf4llm.helpers import document_layout

    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    xref = pagina.insert_image(pagina.rect, pixmap=escaneados.imagen(), keep_proportion=False)
    for _ in range(149):
        documento.new_page(width=ANCHO, height=ALTO).insert_image(
            pymupdf.Rect(0, 0, ANCHO, ALTO), xref=xref, keep_proportion=False
        )
    assert documento.page_count == pdf_a_markdown.ficha.limites.paginas_maximas

    def analizar(*_argumentos: object, **_opciones: object) -> object:
        raise AssertionError("el modelo no debe llegar a ver un escaneado")

    monkeypatch.setattr(document_layout, "parse_document", analizar)
    inicio = time.monotonic()
    with pytest.raises(ErrorHerramienta) as error:
        escaneados.convertir(tmp_path, documento.tobytes())
    assert error.value.codigo == "pdf-escaneado"
    assert time.monotonic() - inicio < 10
    assert escaneados.archivos(tmp_path) == {"entrada.pdf"}


def test_una_imagen_con_dimensiones_enormes_se_clasifica_sin_decodificarla(escaneados: Any) -> None:
    """30 000 x 30 000 píxeles de un bit (112 MB sin comprimir, 100 KB en el PDF): basta la
    cabecera."""
    lado = 30_000
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pymupdf.Rect(0, 0, 10, 10), pixmap=escaneados.imagen())
    pagina.clean_contents()
    contenido = pagina.get_contents()[0]
    nombre = re.search(r"/(\S+) Do", documento.xref_stream(contenido).decode("latin-1"))
    assert nombre is not None
    imagen = pagina.get_images()[0][0]
    documento.update_object(
        imagen,
        f"<< /Type /XObject /Subtype /Image /Width {lado} /Height {lado} "
        "/ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /FlateDecode >>",
    )
    documento.update_stream(
        imagen, zlib.compress(bytes((lado + 7) // 8 * lado), 1), new=False, compress=False
    )
    documento.update_stream(
        contenido, f"q {_COMO_LA_PAGINA} 0 0 cm /{nombre.group(1)} Do Q\n".encode()
    )
    inicio = time.monotonic()
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)
    assert time.monotonic() - inicio < 5


def test_miles_de_imagenes_distintas_en_una_pagina_se_clasifican_deprisa(escaneados: Any) -> None:
    """5000 objetos de imagen distintos (no la misma imagen colocada muchas veces)."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pymupdf.Rect(0, 0, 10, 10), pixmap=escaneados.imagen())
    pagina.clean_contents()
    contenido = pagina.get_contents()[0]
    referencias = []
    for indice in range(5000):
        xref = documento.get_new_xref()
        documento.update_object(
            xref,
            "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
            "/ColorSpace /DeviceGray /BitsPerComponent 8 >>",
        )
        documento.update_stream(xref, bytes([indice % 256]), new=False)
        referencias.append(xref)
    objetos = " ".join(f"/I{i} {x} 0 R" for i, x in enumerate(referencias))
    documento.xref_set_key(pagina.xref, "Resources", f"<< /XObject << {objetos} >> >>")
    colocaciones = "".join(
        f"q {ANCHO / (i % 50 + 1)} 0 0 {ALTO / (i % 40 + 1)} {i % 100} {i % 90} cm /I{i} Do Q\n"
        for i in range(5000)
    )
    documento.update_stream(contenido, colocaciones.encode())
    inicio = time.monotonic()
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)
    assert time.monotonic() - inicio < 10
