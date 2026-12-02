"""`pdf-a-markdown` con PDF escaneados: error `pdf-escaneado` si ninguna página tiene texto y
alguna es una imagen, aviso `paginas-escaneadas` si solo lo son algunas, y lo que no lo es (una
página en blanco, una imagen pequeña, un escaneado con capa de OCR invisible).

Los PDF se generan aquí con PyMuPDF. Las pruebas de punta a punta pasan por la cola y por la API.
"""

import asyncio
import logging
import math
import random
import re
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado
from navaja_api.herramientas.pdf_a_markdown import Opciones, pdf_a_markdown, rapido
from navaja_api.main import crear_app
from navaja_api.trabajos.cola import ColaEnMemoria
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.proceso import ejecutar_trabajo

pytestmark = pytest.mark.usefixtures("motor_cargado")

CONTENIDO = "Zarzaparrilla"
NOMBRE = "escaneo-reservado-ñ-7731"
PDF = {"Content-Type": "application/pdf"}
ANCHO, ALTO = 595.0, 842.0


# --- PDF de prueba -------------------------------------------------------------------------------


def pdf_escaneado(escaneados: Any, paginas: int = 3) -> bytes:
    documento = pymupdf.open()
    for numero in range(paginas):
        escaneados.hoja(documento, numero)
    return documento.tobytes()


def pdf_con_escaneadas_y_texto(escaneados: Any) -> bytes:
    documento = pymupdf.open()
    escaneados.hoja_de_texto(documento)
    escaneados.hoja(documento)
    escaneados.hoja_de_texto(documento, "Final")
    return documento.tobytes()


def pdf_escaneado_con_ocr_invisible(escaneados: Any) -> bytes:
    """Imagen a página completa con el texto reconocido encima, invisible (modo de dibujo 3)."""
    documento = pymupdf.open()
    pagina = escaneados.hoja(documento)
    pagina.insert_text(
        (60, 100), f"Texto reconocido por OCR {CONTENIDO}", fontsize=12, render_mode=3
    )
    return documento.tobytes()


# --- Ayudantes -----------------------------------------------------------------------------------


def _escribir(carpeta: Path, datos: bytes, nombre: str = "entrada.pdf") -> Path:
    ruta = carpeta / nombre
    ruta.write_bytes(datos)
    return ruta


def _error(
    escaneados: Any,
    carpeta: Path,
    datos: bytes,
    opciones: Opciones | None = None,
    nombre: str = "entrada.pdf",
) -> ErrorHerramienta:
    with pytest.raises(ErrorHerramienta) as error:
        escaneados.convertir(carpeta, datos, opciones, nombre)
    return error.value


def _sin_rastro(error: ErrorHerramienta, *textos: str) -> None:
    assert error.__cause__ is None
    assert error.__context__ is None
    traza = "".join(traceback.format_exception(error))
    for texto in textos:
        assert texto not in str(error)
        assert texto not in traza


def _tapan(
    cajas: list[tuple[float, float, float, float]], rect: pymupdf.Rect | None = None
) -> bool:
    """Si esas cajas de imagen (como las da `extractIMGINFO`, sin matriz) tapan una página A4
    sin giro, sin PDF de por medio."""
    pagina = SimpleNamespace(
        rect=rect or pymupdf.Rect(0, 0, ANCHO, ALTO),
        derotation_matrix=pymupdf.Matrix(1, 0, 0, 1, 0, 0),
    )
    return rapido._imagenes_tapan_la_pagina(pagina, [{"bbox": caja} for caja in cajas])


# --- Escaneado entero: error ---------------------------------------------------------------------


@pytest.mark.parametrize("imagenes", ["incluir", "omitir"])
def test_un_pdf_escaneado_entero_falla_y_no_deja_nada(
    tmp_path: Path, imagenes: str, escaneados: Any
) -> None:
    error = _error(
        escaneados,
        tmp_path,
        pdf_escaneado(escaneados),
        Opciones(imagenes=imagenes),  # type: ignore[arg-type]
        nombre=f"{NOMBRE}.pdf",
    )
    assert error.codigo == "pdf-escaneado"
    _sin_rastro(error, NOMBRE, CONTENIDO, str(tmp_path))
    assert escaneados.archivos(tmp_path) == {f"{NOMBRE}.pdf"}
    assert [ruta for ruta in tmp_path.iterdir() if ruta.is_dir()] == []


def test_un_escaneado_con_una_sola_pagina_tambien_falla(tmp_path: Path, escaneados: Any) -> None:
    assert _error(escaneados, tmp_path, pdf_escaneado(escaneados, 1)).codigo == "pdf-escaneado"


def test_un_escaneado_con_paginas_en_blanco_falla(tmp_path: Path, escaneados: Any) -> None:
    documento = pymupdf.open()
    documento.new_page()
    escaneados.hoja(documento)
    assert _error(escaneados, tmp_path, documento.tobytes()).codigo == "pdf-escaneado"


def test_el_error_se_da_antes_del_modelo_de_maquetacion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaneados: Any
) -> None:
    from pymupdf4llm.helpers import document_layout

    llamadas: list[int] = []

    def analizar(*_argumentos: object, **_opciones: object) -> object:
        llamadas.append(1)
        raise AssertionError

    monkeypatch.setattr(document_layout, "parse_document", analizar)
    assert _error(escaneados, tmp_path, pdf_escaneado(escaneados)).codigo == "pdf-escaneado"
    assert llamadas == []


def test_el_error_no_escribe_nada_en_la_salida(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], escaneados: Any
) -> None:
    capfd.readouterr()
    _error(escaneados, tmp_path, pdf_escaneado(escaneados), nombre=f"{NOMBRE}.pdf")
    assert capfd.readouterr() == ("", "")


# --- Escaneado parcial: aviso --------------------------------------------------------------------


@pytest.mark.parametrize("imagenes", ["incluir", "omitir"])
def test_con_algunas_paginas_escaneadas_sale_el_markdown_con_aviso(
    tmp_path: Path, imagenes: str, escaneados: Any
) -> None:
    resultado = escaneados.convertir(
        tmp_path,
        pdf_con_escaneadas_y_texto(escaneados),
        Opciones(imagenes=imagenes),  # type: ignore[arg-type]
    )
    assert resultado.aviso == "paginas-escaneadas"
    texto = resultado.ruta.read_text(encoding="utf-8")
    assert CONTENIDO in texto
    assert "Informe" in texto
    assert "Final" in texto


def _texto_con_dos_imagenes(escaneados: Any, escaneada: bool) -> bytes:
    """Una página de texto con dos imágenes (con el tope en una, una se deja fuera) y, si se
    pide, otra escaneada detrás."""
    documento = pymupdf.open()
    pagina = escaneados.hoja_de_texto(documento)
    pagina.insert_image(pymupdf.Rect(60, 500, 300, 700), pixmap=escaneados.imagen(1))
    pagina.insert_image(pymupdf.Rect(320, 500, 540, 700), pixmap=escaneados.imagen(2))
    if escaneada:
        escaneados.hoja(documento, 3)
    return documento.tobytes()


def test_las_paginas_escaneadas_ganan_a_las_imagenes_omitidas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaneados: Any
) -> None:
    """Un solo aviso: con las dos causas, sale el de las páginas escaneadas."""
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 1)
    (tmp_path / "sola").mkdir()
    (tmp_path / "con").mkdir()
    # Sin la escaneada, el tope sí se alcanza y el aviso es el de las imágenes.
    assert (
        escaneados.convertir(tmp_path / "sola", _texto_con_dos_imagenes(escaneados, False)).aviso
        == "imagenes-omitidas"
    )
    assert (
        escaneados.convertir(tmp_path / "con", _texto_con_dos_imagenes(escaneados, True)).aviso
        == "paginas-escaneadas"
    )


def test_sin_escaneadas_el_aviso_de_imagenes_omitidas_sigue_igual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaneados: Any
) -> None:
    monkeypatch.setattr(rapido, "MAXIMO_IMAGENES", 0)
    documento = pymupdf.open()
    pagina = escaneados.hoja_de_texto(documento)
    pagina.insert_image(pymupdf.Rect(60, 500, 300, 700), pixmap=escaneados.imagen(1))
    assert escaneados.convertir(tmp_path, documento.tobytes()).aviso == "imagenes-omitidas"


# --- Lo que no es un escaneado -------------------------------------------------------------------


def test_un_pdf_en_blanco_no_es_un_escaneado(tmp_path: Path, pdfs: Any, escaneados: Any) -> None:
    resultado = escaneados.convertir(tmp_path, pdfs.con_pikepdf(2))
    assert resultado.aviso is None
    assert resultado.ruta.read_bytes() == b"\n"


def test_un_escaneado_con_capa_de_ocr_invisible_se_convierte_sin_aviso(
    tmp_path: Path, escaneados: Any
) -> None:
    resultado = escaneados.convertir(tmp_path, pdf_escaneado_con_ocr_invisible(escaneados))
    assert resultado.aviso is None
    assert "Texto reconocido por OCR" in escaneados.markdown(resultado)


def test_una_imagen_pequena_en_una_pagina_sin_texto_no_es_un_escaneado(
    tmp_path: Path, escaneados: Any
) -> None:
    documento = pymupdf.open()
    pagina = documento.new_page()
    pagina.insert_image(pymupdf.Rect(100, 100, 250, 220), pixmap=escaneados.imagen())
    resultado = escaneados.convertir(tmp_path, documento.tobytes())
    assert resultado.aviso is None


def test_una_pagina_de_texto_no_es_un_escaneado(tmp_path: Path, escaneados: Any) -> None:
    resultado = escaneados.convertir(tmp_path, _datos_de_texto(escaneados))
    assert resultado.aviso is None
    assert resultado.nombre_sugerido == "documento.md"


def _datos_de_texto(escaneados: Any) -> bytes:
    documento = pymupdf.open()
    escaneados.hoja_de_texto(documento)
    return documento.tobytes()


# --- La clasificación ----------------------------------------------------------------------------


def test_clasifica_cada_pagina(escaneados: Any) -> None:
    documento = pymupdf.open()
    escaneados.hoja_de_texto(documento)
    escaneados.hoja(documento)
    documento.new_page()  # En blanco: no cuenta.
    assert escaneados.clasificar(documento.tobytes()) == (1, 1)


@pytest.mark.parametrize(
    ("texto", "escaneada"),
    [
        ("12", True),  # Un número de página no le da texto a un escaneado.
        ("a" * rapido.MAXIMO_CARACTERES_ESCANEADA, True),
        ("a" * (rapido.MAXIMO_CARACTERES_ESCANEADA + 1), False),
        ("Figura 1: ventas del primer trimestre", False),
    ],
)
def test_el_umbral_de_texto(texto: str, escaneada: bool, escaneados: Any) -> None:
    documento = pymupdf.open()
    pagina = escaneados.hoja(documento)
    pagina.insert_text((60, 100), texto, fontsize=9, color=(0, 0, 0))
    assert escaneados.clasificar(documento.tobytes()) == ((0, 1) if escaneada else (1, 0))


def test_los_espacios_no_cuentan_como_texto(escaneados: Any) -> None:
    documento = pymupdf.open()
    pagina = escaneados.hoja(documento)
    pagina.insert_text((60, 100), "a b c d e f g h i j " * 2, fontsize=9)  # 20 caracteres.
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


@pytest.mark.parametrize(
    ("rect", "escaneada"),
    [
        (pymupdf.Rect(0, 0, ANCHO, ALTO), True),
        (pymupdf.Rect(30, 30, ANCHO - 30, ALTO - 30), True),  # Con márgenes.
        (pymupdf.Rect(0, 0, ANCHO, ALTO * 0.6), True),
        (pymupdf.Rect(0, 0, ANCHO, ALTO * 0.4), False),
        (pymupdf.Rect(100, 100, 250, 220), False),
    ],
)
def test_la_fraccion_de_la_pagina_que_tapan_las_imagenes(
    rect: pymupdf.Rect, escaneada: bool, escaneados: Any
) -> None:
    documento = pymupdf.open()
    pagina = documento.new_page()
    pagina.insert_image(rect, pixmap=escaneados.imagen(), keep_proportion=False)
    assert escaneados.clasificar(documento.tobytes()) == ((0, 1) if escaneada else (0, 0))


def test_dos_imagenes_juntas_suman_su_area(escaneados: Any) -> None:
    """Un escaneado a doble página, o una página en dos tiras, también lo es."""
    documento = pymupdf.open()
    pagina = documento.new_page()
    pagina.insert_image(
        pymupdf.Rect(0, 0, ANCHO, ALTO * 0.3), pixmap=escaneados.imagen(1), keep_proportion=False
    )
    pagina.insert_image(
        pymupdf.Rect(0, ALTO * 0.35, ANCHO, ALTO * 0.65),
        pixmap=escaneados.imagen(2),
        keep_proportion=False,
    )
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


def test_dos_imagenes_solapadas_no_cuentan_dos_veces(escaneados: Any) -> None:
    documento = pymupdf.open()
    pagina = documento.new_page()
    # Cada una tapa el 40 % y están en el mismo sitio: la unión es el 40 %.
    for semilla in (1, 2):
        pagina.insert_image(
            pymupdf.Rect(0, 0, ANCHO, ALTO * 0.4),
            pixmap=escaneados.imagen(semilla),
            keep_proportion=False,
        )
    assert escaneados.clasificar(documento.tobytes()) == (0, 0)


@pytest.mark.parametrize("giro", [90, 180, 270])
def test_una_pagina_escaneada_girada_tambien_se_reconoce(
    giro: int, tmp_path: Path, escaneados: Any
) -> None:
    documento = pymupdf.open()
    pagina = escaneados.hoja(documento)
    pagina.set_rotation(giro)
    datos = documento.tobytes()
    assert escaneados.clasificar(datos) == (0, 1)
    assert _error(escaneados, tmp_path, datos).codigo == "pdf-escaneado"


def test_una_imagen_pequena_en_una_pagina_girada_no_es_un_escaneado(escaneados: Any) -> None:
    documento = pymupdf.open()
    pagina = documento.new_page()
    pagina.insert_image(
        pymupdf.Rect(0, 0, 200, ALTO), pixmap=escaneados.imagen(), keep_proportion=False
    )
    pagina.set_rotation(90)
    assert escaneados.clasificar(documento.tobytes()) == (0, 0)


def test_una_pagina_con_otro_mediabox_y_cropbox(escaneados: Any) -> None:
    """El MediaBox cambia de verdad (fuera del origen y más grande) y el CropBox recorta la
    parte de la página que se ve; la imagen llena lo que se ve."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=300, height=400)
    documento.xref_set_key(pagina.xref, "MediaBox", "[-200 -300 400 500]")
    documento.xref_set_key(pagina.xref, "CropBox", "[-100 -200 300 400]")
    documento = pymupdf.open(stream=documento.tobytes(), filetype="pdf")
    pagina = documento[0]
    assert pagina.mediabox.width == 600 and pagina.mediabox.height == 800
    assert pagina.rect.width == 400 and pagina.rect.height == 600
    pagina.insert_image(pagina.rect, pixmap=escaneados.imagen(), keep_proportion=False)
    assert escaneados.clasificar(documento.tobytes()) == (0, 1)


# --- Cajas de imagen raras (sin PDF de por medio) ------------------------------------------------


def test_una_caja_enorme_o_con_numeros_imposibles_no_rompe_ni_tapa_de_mas() -> None:
    nan, infinito = math.nan, math.inf
    cajas = [
        (nan, 0, 100, 100),
        (0, 0, infinito, infinito),
        (-infinito, -infinito, infinito, infinito),
        (100, 100, 50, 50),  # Al revés: sin área.
        (-500, -500, -100, -100),  # Fuera de la página.
        (ANCHO + 10, 0, ANCHO + 500, ALTO),
        (0, 0, 0, ALTO),
    ]
    assert _tapan(cajas) is False


def test_una_caja_enorme_y_finita_tapa_la_pagina() -> None:
    assert _tapan([(-1e9, -1e9, 1e9, 1e9)]) is True


def test_miles_de_cajas_cuestan_poco_y_no_inflan_la_cobertura() -> None:
    # 20 000 cajas iguales que tapan el 10 % cada una: la unión es el 10 %, no la suma.
    cajas = [(0.0, 0.0, ANCHO, ALTO * 0.1)] * 20_000
    inicio = time.monotonic()
    assert _tapan(cajas) is False
    # Y miles de cajas diminutas distintas: ninguna llega, aunque sumen más que la página.
    cajas = [
        (float(i % 500), float(i % 800), float(i % 500) + 1, float(i % 800) + 1)
        for i in range(20_000)
    ]
    assert _tapan(cajas) is False
    assert time.monotonic() - inicio < 5


def test_la_union_exacta_coincide_con_la_cuadricula() -> None:
    """`_area_unida` (barrido con árbol de segmentos) contra el cálculo ingenuo de siempre: una
    cuadrícula con las coordenadas de las cajas."""
    azar = random.Random(7)
    for _ in range(40):
        cajas = []
        for _ in range(azar.randint(1, 25)):
            x0, y0 = azar.randint(0, 20), azar.randint(0, 20)
            cajas.append((x0, y0, x0 + azar.randint(1, 15), y0 + azar.randint(1, 15)))
        xs = sorted({x for c in cajas for x in (c[0], c[2])})
        ys = sorted({y for c in cajas for y in (c[1], c[3])})
        esperada = sum(
            (x1 - x0) * (y1 - y0)
            for x0, x1 in zip(xs, xs[1:], strict=False)
            for y0, y1 in zip(ys, ys[1:], strict=False)
            if any(c[0] <= x0 and x1 <= c[2] and c[1] <= y0 and y1 <= c[3] for c in cajas)
        )
        assert rapido._area_unida([tuple(map(float, c)) for c in cajas], math.inf) == esperada


def test_con_mas_cajas_que_el_tope_solo_cuentan_las_mayores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Por encima de `MAXIMO_CAJAS_DE_IMAGEN` la fracción es un mínimo: nunca de más."""
    tiras = [(0.0, i * ALTO / 10, ANCHO, (i + 1) * ALTO / 10) for i in range(10)]
    assert _tapan(tiras) is True
    monkeypatch.setattr(rapido, "MAXIMO_CAJAS_DE_IMAGEN", 4)
    assert _tapan(tiras) is False


def test_una_pagina_sin_area_no_es_un_escaneado() -> None:
    assert _tapan([(0.0, 0.0, 10.0, 10.0)], pymupdf.Rect(0, 0, 0, 0)) is False


def _pdf_con_la_imagen_colocada_muchas_veces(escaneados: Any, veces: int, alto: int) -> bytes:
    """Una página sin texto con la misma imagen colocada `veces` veces, en cajas de 5000 de ancho
    (muy por fuera de la página) y `alto` de alto, a distintas alturas."""
    documento = pymupdf.open()
    pagina = documento.new_page(width=ANCHO, height=ALTO)
    pagina.insert_image(pymupdf.Rect(0, 0, 10, 10), pixmap=escaneados.imagen())
    pagina.clean_contents()
    xref = pagina.get_contents()[0]
    nombre = re.search(r"/(\S+) Do", documento.xref_stream(xref).decode("latin-1"))
    assert nombre is not None
    colocaciones = "".join(
        f"q 5000 0 0 {alto} {(n % 7) * 50 - 100} {100 + n % 5} cm /{nombre.group(1)} Do Q\n"
        for n in range(veces)
    )
    documento.update_stream(xref, colocaciones.encode())
    return documento.tobytes()


@pytest.mark.parametrize(("alto", "escaneada"), [(300, False), (700, True)])
def test_una_pagina_con_miles_de_imagenes_se_clasifica_deprisa(
    alto: int, escaneada: bool, escaneados: Any
) -> None:
    """20 000 colocaciones de la misma imagen: se leen las cabeceras y no se pinta nada."""
    datos = _pdf_con_la_imagen_colocada_muchas_veces(escaneados, 20_000, alto)
    inicio = time.monotonic()
    assert escaneados.clasificar(datos) == ((0, 1) if escaneada else (0, 0))
    assert time.monotonic() - inicio < 10


# --- Fallos al clasificar ------------------------------------------------------------------------


def test_si_falla_al_mirar_una_pagina_no_cuenta_como_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaneados: Any
) -> None:
    """Ni escaneada ni con texto: un PDF cuyas páginas no se pueden mirar da un `.md` vacío, sin
    error, aviso ni rastro de la excepción."""

    def fallar(*_argumentos: object) -> bool:
        raise ValueError(f"{tmp_path} {CONTENIDO}")

    monkeypatch.setattr(rapido, "_imagenes_tapan_la_pagina", fallar)
    resultado = escaneados.convertir(tmp_path, pdf_escaneado(escaneados), nombre=f"{NOMBRE}.pdf")
    assert resultado.aviso is None
    assert resultado.ruta.read_bytes() == b"\n"


def test_una_pagina_que_falla_no_tapa_el_error_de_las_demas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaneados: Any
) -> None:
    original = rapido._imagenes_tapan_la_pagina
    llamadas: list[int] = []

    def fallar_la_primera(*argumentos: Any) -> bool:
        llamadas.append(1)
        if len(llamadas) == 1:
            raise ValueError(str(tmp_path))
        return original(*argumentos)

    monkeypatch.setattr(rapido, "_imagenes_tapan_la_pagina", fallar_la_primera)
    error = _error(escaneados, tmp_path, pdf_escaneado(escaneados), nombre=f"{NOMBRE}.pdf")
    assert error.codigo == "pdf-escaneado"
    _sin_rastro(error, NOMBRE, str(tmp_path))
    assert len(llamadas) >= 3


def test_se_agota_el_tiempo_al_clasificar(tmp_path: Path, escaneados: Any) -> None:
    documento = pymupdf.open(stream=pdf_escaneado(escaneados), filetype="pdf")
    with pytest.raises(BaseException) as error:  # noqa: PT011
        rapido._clasificar_paginas(documento, time.monotonic() - 1)
    assert error.type is rapido._TiempoAgotado
    documento.close()


# --- De punta a punta ----------------------------------------------------------------------------


def _por_la_cola(carpeta: Path, datos: bytes) -> Trabajo:
    """Un trabajo por la cola de verdad, en su proceso aislado."""
    carpeta.mkdir()
    entrada = _escribir(carpeta, datos)
    trabajo = Trabajo(
        id="t1",
        carpeta=carpeta,
        funcion=ejecutar_trabajo,
        argumentos=("pdf-a-markdown", (str(entrada),), str(carpeta), {}),
        creado=time.monotonic(),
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


def test_por_la_cola_un_escaneado_da_pdf_escaneado_sin_resultado(
    tmp_path: Path, escaneados: Any
) -> None:
    trabajo = _por_la_cola(tmp_path / "trabajo", pdf_escaneado(escaneados))
    assert (trabajo.estado, trabajo.codigo) == ("error", "pdf-escaneado")
    assert trabajo.resultado is None
    assert escaneados.archivos(tmp_path / "trabajo") <= {"entrada.pdf"}


def test_por_la_cola_un_escaneado_parcial_lleva_aviso(tmp_path: Path, escaneados: Any) -> None:
    trabajo = _por_la_cola(tmp_path / "trabajo", pdf_con_escaneadas_y_texto(escaneados))
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    assert trabajo.resultado.aviso == "paginas-escaneadas"
    assert CONTENIDO in trabajo.resultado.ruta.read_text(encoding="utf-8")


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


def test_por_la_api_un_escaneado_da_el_codigo_y_borra_la_carpeta(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    escaneados: Any,
) -> None:
    base = tmp_path / "base"
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(Config(carpeta_trabajos=base))) as c:
        respuesta = c.post(
            "/api/trabajos",
            params={"herramienta": "pdf-a-markdown", "nombre": f"{NOMBRE}.pdf"},
            content=pdf_escaneado(escaneados),
            headers=PDF,
        )
        assert respuesta.status_code == 202
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(c, id_trabajo)
        assert (estado["estado"], estado["codigo"]) == ("error", "pdf-escaneado")
        assert estado.get("aviso") is None
        limite = time.monotonic() + 10
        while (base / id_trabajo).exists() and time.monotonic() < limite:
            time.sleep(0.05)
        assert not (base / id_trabajo).exists()
        assert c.get(f"/api/trabajos/{id_trabajo}/resultado").status_code in (404, 409)
    salida, errores = capfd.readouterr()
    registros = _registros(caplog) + salida + errores
    assert "resultado=pdf-escaneado" in registros
    for prohibido in (NOMBRE, CONTENIDO, id_trabajo, str(base)):
        assert prohibido not in registros


def test_por_la_api_un_escaneado_parcial_se_descarga_con_el_aviso(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, escaneados: Any
) -> None:
    base = tmp_path / "base"
    with caplog.at_level(logging.DEBUG), TestClient(crear_app(Config(carpeta_trabajos=base))) as c:
        respuesta = c.post(
            "/api/trabajos",
            params={"herramienta": "pdf-a-markdown"},
            content=pdf_con_escaneadas_y_texto(escaneados),
            headers=PDF,
        )
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(c, id_trabajo)
        assert estado["estado"] == "terminado", estado
        assert estado["aviso"] == "paginas-escaneadas"
        descarga = c.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert descarga.status_code == 200
    assert descarga.headers["content-type"].split(";")[0] == "text/markdown"
    assert CONTENIDO in descarga.content.decode("utf-8")
    registros = _registros(caplog)
    assert id_trabajo not in registros
    assert re.search(r"herramienta=pdf-a-markdown", registros)
