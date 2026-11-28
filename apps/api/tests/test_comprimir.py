"""Herramienta `comprimir`: opciones, cómo lanza Ghostscript y qué devuelve.

Las pruebas con Ghostscript de verdad usan el fixture `ghostscript`: sin `gs` se saltan, salvo en
la CI, donde fallan. Las demás simulan `subprocess.run` y corren en cualquier equipo.
"""

import asyncio
import contextlib
import logging
import random
import subprocess
import time
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas.comprimir import Opciones, comprimir
from navaja_api.herramientas.comprimir import herramienta as modulo
from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, ejecutar_herramienta
from navaja_api.main import crear_app
from navaja_api.trabajos.cola import ColaEnMemoria
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.proceso import ejecutar_trabajo

CrearPdf = Callable[..., Path]
NOMBRE = "informe-reservado-ñ-4417"


def _pdf(objetos: list[bytes]) -> bytes:
    """PDF con esos objetos (el 1 debe ser el catálogo) y su tabla de referencias."""
    partes = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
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


def pdf_con_imagen(lado: int = 900, puntos: int = 108) -> bytes:
    """Una página con una imagen RGB de `lado`×`lado` píxeles de ruido en `puntos` puntos
    (con 900 en 108 puntos, 600 ppp): los tres niveles la reducen, cada uno más."""
    pixeles = random.Random(7).randbytes(lado * lado * 3)
    imagen = zlib.compress(pixeles, 1)
    contenido = b"q %d 0 0 %d 72 72 cm /Im0 Do Q" % (puntos, puntos)
    return _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 252 252]"
            b" /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB"
            b" /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
            % (lado, lado, len(imagen))
            + imagen
            + b"\nendstream",
            b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
        ]
    )


# --- Opciones ------------------------------------------------------------------------------------


def test_por_defecto_el_nivel_es_media() -> None:
    assert Opciones().nivel == "media"
    assert set(modulo.AJUSTES) == {"baja", "media", "alta"}


@pytest.mark.parametrize(
    "opciones",
    [{"nivel": "maxima"}, {"nivel": 3}, {"nivel": None}, {"nivel": "media", "extra": 1}],
)
def test_unas_opciones_no_validas_fallan_antes_de_lanzar_nada(
    opciones: dict[str, object],
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_lanzar(*_: object, **__: object) -> None:
        raise AssertionError("No debía lanzar Ghostscript")

    monkeypatch.setattr(modulo.subprocess, "run", no_lanzar)
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [pdf_de_prueba()], carpeta_trabajo, opciones)
    assert error.value.codigo == "opciones-no-validas"


# --- Con Ghostscript simulado --------------------------------------------------------------------


class _GhostscriptFalso:
    """Sustituye a `subprocess.run`: apunta la llamada y escribe la salida que se le diga."""

    def __init__(self, salida: bytes | None = b"%PDF-1.7\n%%EOF\n", codigo: int = 0) -> None:
        self.salida = salida
        self.codigo = codigo
        self.llamadas: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, argumentos: list[str], **opciones: Any) -> subprocess.CompletedProcess[None]:
        self.llamadas.append((argumentos, opciones))
        destino = next(a for a in argumentos if a.startswith("-sOutputFile="))
        if self.salida is not None:
            Path(destino.removeprefix("-sOutputFile=").replace("%%", "%")).write_bytes(self.salida)
        return subprocess.CompletedProcess(argumentos, self.codigo)


@pytest.fixture
def falso(monkeypatch: pytest.MonkeyPatch, pdf_en_bytes: Callable[..., bytes]) -> _GhostscriptFalso:
    # Por defecto escribe un PDF válido de una página, como la entrada de las pruebas.
    gs = _GhostscriptFalso(salida=pdf_en_bytes())
    monkeypatch.setattr(modulo.shutil, "which", lambda nombre: f"/usr/bin/{nombre}")
    monkeypatch.setattr(modulo.subprocess, "run", gs)
    monkeypatch.setenv("GS_OPTIONS", "-dNOSAFER")
    return gs


@pytest.mark.parametrize(
    ("nivel", "ajuste"), [("baja", "/printer"), ("media", "/ebook"), ("alta", "/screen")]
)
def test_lanza_ghostscript_seguro_y_sin_shell(
    nivel: str,
    ajuste: str,
    falso: _GhostscriptFalso,
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
) -> None:
    entrada = pdf_de_prueba(f"{NOMBRE}.pdf", tamano=4096)
    ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {"nivel": nivel})
    [(argumentos, opciones)] = falso.llamadas
    assert argumentos[0] == "/usr/bin/gs"
    assert {"-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-sDEVICE=pdfwrite"} <= set(argumentos)
    assert f"-dPDFSETTINGS={ajuste}" in argumentos
    assert "-dNOSAFER" not in argumentos
    assert argumentos[-2:] == ["-f", str(entrada)]
    salida = carpeta_trabajo.resolve() / "comprimido.pdf"
    assert f"-sOutputFile={salida}".replace("%", "%%") in argumentos
    assert opciones.get("shell", False) is False
    for flujo in ("stdin", "stdout", "stderr"):
        assert opciones[flujo] == subprocess.DEVNULL
    assert 0 < opciones["timeout"] <= 120
    assert Path(opciones["cwd"]) == carpeta_trabajo.resolve()
    entorno = opciones["env"]
    assert "GS_OPTIONS" not in entorno
    assert set(entorno) <= {"PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "HOME", "LC_ALL"}
    for nombre in ("TMPDIR", "TEMP", "TMP", "HOME"):
        assert entorno[nombre] == str(carpeta_trabajo.resolve())


def test_un_porcentaje_en_la_carpeta_no_cambia_el_nombre_de_salida(
    falso: _GhostscriptFalso, pdf_de_prueba: CrearPdf, tmp_path: Path
) -> None:
    carpeta = tmp_path / "con-%d-raro"
    carpeta.mkdir()
    resultado = ejecutar_herramienta(comprimir, [pdf_de_prueba(tamano=4096)], carpeta, {})
    [(argumentos, _)] = falso.llamadas
    [salida] = [a for a in argumentos if a.startswith("-sOutputFile=")]
    assert "con-%%d-raro" in salida
    assert resultado.ruta == (carpeta / "comprimido.pdf").resolve()


def test_si_pesa_menos_devuelve_el_comprimido(
    falso: _GhostscriptFalso, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    resultado = ejecutar_herramienta(comprimir, [pdf_de_prueba(tamano=4096)], carpeta_trabajo, {})
    assert resultado.ruta == (carpeta_trabajo / "comprimido.pdf").resolve()
    assert resultado.nombre_sugerido == "comprimido.pdf"
    assert resultado.tipo_mime == "application/pdf"
    assert resultado.aviso is None


@pytest.mark.parametrize("extra", [0, 1, 5000])
def test_si_pesa_igual_o_mas_devuelve_el_original_y_avisa(
    extra: int,
    falso: _GhostscriptFalso,
    pdf_de_prueba: CrearPdf,
    pdf_en_bytes: Callable[..., bytes],
    carpeta_trabajo: Path,
) -> None:
    entrada = pdf_de_prueba(tamano=4096)
    falso.salida = pdf_en_bytes(4096 + extra)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.nombre_sugerido == "original.pdf"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()
    assert resultado.ruta.is_relative_to(carpeta_trabajo.resolve())
    assert not (carpeta_trabajo / "comprimido.pdf").exists()


def test_el_original_dentro_de_la_carpeta_no_ocupa_el_doble(
    falso: _GhostscriptFalso, pdf_en_bytes: Callable[..., bytes], carpeta_trabajo: Path
) -> None:
    # Como en un trabajo de verdad: la entrada está en la carpeta y se borra al terminar.
    entrada = carpeta_trabajo / "entrada.pdf"
    entrada.write_bytes(pdf_en_bytes(600))
    falso.salida = pdf_en_bytes(700)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    original = entrada.read_bytes()
    entrada.unlink()
    assert resultado.ruta.read_bytes() == original


@pytest.mark.parametrize(
    ("salida", "codigo"),
    [(None, 0), (b"", 0), (b"no es un pdf", 0), (b"%PDF-1.7\n%%EOF\n", 1)],
    ids=["sin-salida", "vacia", "no-es-pdf", "codigo-de-error"],
)
def test_si_ghostscript_falla_es_desconocido_y_no_deja_salida(
    salida: bytes | None,
    codigo: int,
    falso: _GhostscriptFalso,
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
) -> None:
    falso.salida, falso.codigo = salida, codigo
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [pdf_de_prueba(tamano=4096)], carpeta_trabajo, {})
    assert error.value.codigo == "desconocido"
    assert not (carpeta_trabajo / "comprimido.pdf").exists()


def test_si_ghostscript_se_pasa_de_tiempo_es_tiempo_agotado(
    falso: _GhostscriptFalso,
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def lento(argumentos: list[str], **opciones: Any) -> None:
        raise subprocess.TimeoutExpired(argumentos, opciones["timeout"])

    monkeypatch.setattr(modulo.subprocess, "run", lento)
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [pdf_de_prueba()], carpeta_trabajo, {})
    assert error.value.codigo == "tiempo-agotado"
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


def test_sin_ghostscript_instalado_es_desconocido(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo.shutil, "which", lambda _: None)
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [pdf_de_prueba()], carpeta_trabajo, {})
    assert error.value.codigo == "desconocido"


def test_declara_ghostscript_y_los_limites_de_la_arquitectura() -> None:
    assert comprimir.programas == ("gs",)
    assert comprimir.ficha.donde == "servidor"
    assert comprimir.ficha.limites.paginas_maximas == 300
    assert comprimir.ficha.limites.tamano_maximo_bytes == 50 * 1024 * 1024
    assert (comprimir.ficha.entrada.minimo_archivos, comprimir.ficha.entrada.maximo_archivos) == (
        1,
        1,
    )


# --- Con Ghostscript de verdad -------------------------------------------------------------------


@pytest.mark.usefixtures("ghostscript")
def test_los_tres_niveles_reducen_cada_uno_mas(tmp_path: Path) -> None:
    entrada = tmp_path / "con-imagen.pdf"
    entrada.write_bytes(pdf_con_imagen())
    tamanos = {}
    for nivel in ("baja", "media", "alta"):
        carpeta = tmp_path / nivel
        carpeta.mkdir()
        resultado = ejecutar_herramienta(comprimir, [entrada], carpeta, {"nivel": nivel})
        assert resultado.aviso is None, nivel
        assert resultado.nombre_sugerido == "comprimido.pdf"
        assert resultado.ruta.read_bytes().startswith(b"%PDF-")
        tamanos[nivel] = resultado.ruta.stat().st_size
    assert tamanos["alta"] < tamanos["media"] < tamanos["baja"] < entrada.stat().st_size


@pytest.mark.usefixtures("ghostscript")
def test_con_gs_si_no_reduce_devuelve_el_original_tal_cual(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    # El PDF mínimo de las pruebas ocupa unos cientos de bytes: reescrito, ocupa más.
    entrada = pdf_de_prueba()
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {"nivel": "alta"})
    assert resultado.aviso == "original-devuelto"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()


def _raros() -> dict[str, bytes]:
    base = pdf_con_imagen(lado=60)
    return {
        "truncado": base[: len(base) // 2],
        "solo-cabecera": b"%PDF-1.7\n",
        "basura": b"%PDF-1.4\n" + random.Random(3).randbytes(20_000),
        "paginas-en-bucle": _pdf(
            [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [2 0 R 3 0 R] /Count 2 >>",
                b"<< /Type /Pages /Parent 2 0 R /Kids [2 0 R] /Count 1 >>",
            ]
        ),
        "postscript": b"%PDF-1.4\n(/etc/passwd) (r) file 100 string readstring pop print\n",
        "javascript": _pdf(
            [
                b"<< /Type /Catalog /Pages 2 0 R /OpenAction 4 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] >>",
                b"<< /S /JavaScript /JS (app.alert(1)) >>",
            ]
        ),
        "longitud-falsa": base.replace(b"/Length ", b"/Length 9", 1),
    }


@pytest.mark.usefixtures("ghostscript")
@pytest.mark.parametrize("nombre", list(_raros()))
def test_un_pdf_raro_no_cuelga_ni_escribe_fuera(nombre: str, tmp_path: Path) -> None:
    entrada = tmp_path / "raro.pdf"
    entrada.write_bytes(_raros()[nombre])
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    antes = sorted(p.name for p in tmp_path.iterdir())
    inicio = time.monotonic()
    try:
        resultado = ejecutar_herramienta(comprimir, [entrada], carpeta, {"nivel": "alta"})
    except ErrorHerramienta as error:
        # Los rotos que qpdf no puede reparar ya no llegan a Ghostscript (validación común).
        assert error.codigo in ("desconocido", "tiempo-agotado", "pdf-danado", "sin-paginas")
    else:
        assert resultado.ruta.is_relative_to(carpeta.resolve())
        assert resultado.ruta.read_bytes().startswith(b"%PDF-")
        assert b"root:" not in resultado.ruta.read_bytes()
    assert time.monotonic() - inicio < modulo.tiempo_maximo_s()
    assert sorted(p.name for p in tmp_path.iterdir()) == antes


@pytest.mark.usefixtures("ghostscript")
def test_la_salida_de_ghostscript_no_llega_a_ningun_registro(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    # Un PDF roto hace que Ghostscript escriba errores y avisos con trozos del archivo.
    entrada = tmp_path / f"{NOMBRE}.pdf"
    entrada.write_bytes(
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 9 0 R >> endobj\n" + NOMBRE.encode()
    )
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    with caplog.at_level(logging.DEBUG), contextlib.suppress(ErrorHerramienta):
        ejecutar_herramienta(comprimir, [entrada], carpeta, {})
    salida, errores = capfd.readouterr()
    for texto in (salida, errores, caplog.text):
        assert "Ghostscript" not in texto
        assert "Error" not in texto
        assert NOMBRE not in texto


@pytest.mark.usefixtures("ghostscript")
def test_un_trabajo_de_verdad_comprime_dentro_del_proceso_aislado(tmp_path: Path) -> None:
    """Con todo el aislamiento del proceso (Landlock y seccomp en Linux): Ghostscript tiene lo
    que necesita para leer, escribir y cargar sus recursos y fuentes."""
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    entrada = carpeta / "entrada.pdf"
    entrada.write_bytes(pdf_con_imagen())
    trabajo = Trabajo(
        id="t1",
        carpeta=carpeta,
        funcion=ejecutar_trabajo,
        argumentos=("comprimir", (str(entrada),), str(carpeta), {"nivel": "media"}),
        creado=time.monotonic(),
    )

    async def escenario() -> None:
        cola = ColaEnMemoria(
            simultaneos=1, capacidad=1, tiempo_maximo_s=60, al_terminar=lambda _: None
        )
        await cola.iniciar()
        try:
            cola.encolar(trabajo)
            limite = time.monotonic() + 90
            while trabajo.estado not in ("terminado", "error"):
                assert time.monotonic() < limite
                await asyncio.sleep(0.05)
        finally:
            await cola.detener()

    asyncio.run(escenario())
    assert trabajo.estado == "terminado", trabajo.codigo
    assert isinstance(trabajo.resultado, Resultado)
    assert trabajo.resultado.aviso is None
    assert 0 < trabajo.resultado.ruta.stat().st_size < entrada.stat().st_size


# --- Por la API ----------------------------------------------------------------------------------


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, object]:
    limite = time.monotonic() + 90
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


PDF = {"Content-Type": "application/pdf"}


def test_por_la_api_unas_opciones_no_validas_acaban_en_error(tmp_path: Path) -> None:
    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base"))) as cliente:
        respuesta = cliente.post(
            "/api/trabajos",
            params={"herramienta": "comprimir"},
            content=pdf_con_imagen(lado=30),
            headers={**PDF, "X-Navaja-Opciones": '{"nivel": "extrema"}'},
        )
        assert respuesta.status_code == 202
        estado = _esperar_fin(cliente, respuesta.json()["id"])
    assert (estado["estado"], estado["codigo"]) == ("error", "opciones-no-validas")


@pytest.mark.usefixtures("ghostscript")
def test_por_la_api_de_punta_a_punta(tmp_path: Path) -> None:
    datos = pdf_con_imagen()
    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base"))) as cliente:
        respuesta = cliente.post(
            "/api/trabajos",
            params={"herramienta": "comprimir"},
            content=datos,
            headers={**PDF, "X-Navaja-Opciones": '{"nivel": "alta"}'},
        )
        id_trabajo = respuesta.json()["id"]
        estado = _esperar_fin(cliente, id_trabajo)
        assert estado["estado"] == "terminado", estado
        assert estado["aviso"] is None
        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert descarga.status_code == 200
    assert 'filename="comprimido.pdf"' in descarga.headers["content-disposition"]
    assert descarga.content.startswith(b"%PDF-")
    assert len(descarga.content) < len(datos)


@pytest.mark.usefixtures("ghostscript")
def test_por_la_api_el_estado_avisa_si_se_devuelve_el_original(
    tmp_path: Path, pdf_de_prueba: CrearPdf
) -> None:
    datos = pdf_de_prueba().read_bytes()
    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base"))) as cliente:
        id_trabajo = cliente.post(
            "/api/trabajos", params={"herramienta": "comprimir"}, content=datos, headers=PDF
        ).json()["id"]
        estado = _esperar_fin(cliente, id_trabajo)
        assert (estado["estado"], estado["aviso"]) == ("terminado", "original-devuelto")
        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert descarga.content == datos
    assert 'filename="original.pdf"' in descarga.headers["content-disposition"]
