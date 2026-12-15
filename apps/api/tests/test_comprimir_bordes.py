"""`comprimir` en los bordes: Ghostscript que se porta mal, rutas raras y la API de punta a punta.

Tres bloques:

- Con `subprocess.run` simulado (corre en cualquier equipo): salidas vacías, que no son PDF,
  enormes, a medias, códigos de error, tiempo agotado, rutas con `%`, espacios y unicode, y el
  original que no se puede enlazar.
- Por la API, con un `gs` falso en el `PATH` (un guion de Python): los procesos de los trabajos
  heredan el `PATH` y lanzan ese en lugar del de verdad. Así se prueban los estados, el aviso, la
  descarga única, el presupuesto de bytes y los registros sin depender de Ghostscript. Con
  Landlock (Linux con kernel moderno, como la CI) el trabajo no puede ejecutar nada fuera de las
  rutas del sistema, así que allí se saltan: lo mismo lo cubren las pruebas con `gs` de verdad.
- Con Ghostscript de verdad (fixture `ghostscript`: se salta sin `gs`, falla en la CI).
"""

import contextlib
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas import plazo as plazo_modulo
from navaja_api.herramientas.comprimir import comprimir
from navaja_api.herramientas.comprimir import herramienta as modulo
from navaja_api.herramientas.contrato import ErrorHerramienta, ejecutar_herramienta
from navaja_api.main import crear_app
from navaja_api.seguridad.aislamiento import version_landlock

CrearPdf = Callable[..., Path]
MARCA = "contenido-reservado-ñ-7781"
PDF = {"Content-Type": "application/pdf"}


def _pdf_paginas(paginas: int, relleno: bytes = b"") -> bytes:
    """PDF de `paginas` páginas en blanco (con `relleno` en un comentario), con su xref."""
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>"
        % (b" ".join(b"%d 0 R" % (3 + i) for i in range(paginas)), paginas),
    ]
    objetos += [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"] * paginas
    partes = bytearray(b"%PDF-1.4\n")
    if relleno:
        partes += b"%" + relleno + b"\n"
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


# --- Con subprocess.run simulado -----------------------------------------------------------------


class _Gs:
    """Sustituye a `subprocess.run`. `accion(entrada, salida)` hace lo que haría Ghostscript y
    devuelve el código de salida; si lanza, la excepción sale de `run`."""

    def __init__(self) -> None:
        # Por defecto, un PDF válido de una página, como la entrada de las pruebas.
        self.accion: Callable[[Path, Path], int] = lambda _e, s: (
            s.write_bytes(_pdf_paginas(1)),
            0,
        )[1]
        self.llamadas: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, argumentos: list[str], **opciones: Any) -> subprocess.CompletedProcess[None]:
        self.llamadas.append((argumentos, opciones))
        [destino] = [a for a in argumentos if a.startswith("-sOutputFile=")]
        salida = Path(destino.removeprefix("-sOutputFile=").replace("%%", "%"))
        entrada = Path(argumentos[argumentos.index("-f") + 1])
        return subprocess.CompletedProcess(argumentos, self.accion(entrada, salida))


@pytest.fixture
def gs(monkeypatch: pytest.MonkeyPatch) -> _Gs:
    falso = _Gs()
    monkeypatch.setattr(modulo.shutil, "which", lambda nombre: f"/usr/bin/{nombre}")
    monkeypatch.setattr(modulo.subprocess, "run", falso)
    return falso


def _codigo(herramienta: Any, entrada: Path, carpeta: Path, opciones: Any = None) -> str:
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, [entrada], carpeta, opciones or {})
    return error.value.codigo


@pytest.mark.parametrize("codigo", [-9, 255], ids=["sigkill", "255"])
def test_si_ghostscript_muere_a_medias_no_queda_la_salida_parcial(
    codigo: int, gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    # Matado por el OOM: el PDF a medias empieza bien y pesa menos que la entrada, pero no se
    # puede devolver.
    def a_medias(_entrada: Path, salida: Path) -> int:
        salida.write_bytes(b"%PDF-1.7\n1 0 obj << /Type")
        return codigo

    gs.accion = a_medias
    assert _codigo(comprimir, pdf_de_prueba(tamano=4096), carpeta_trabajo) == "desconocido"
    assert list(carpeta_trabajo.iterdir()) == []


def test_si_ghostscript_muere_por_sigxfsz_devuelve_el_original_y_avisa(
    gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    # Lo comprimido no cabe en RLIMIT_FSIZE: el kernel lo mata con SIGXFSZ (25 en Linux). El
    # PDF a medias no vale, pero el original sí, y pesa menos que el tope.
    def demasiado_grande(_entrada: Path, salida: Path) -> int:
        salida.write_bytes(b"%PDF-1.7\n1 0 obj << /Type")
        return -25

    gs.accion = demasiado_grande
    entrada = pdf_de_prueba(tamano=4096)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.nombre_sugerido == "original.pdf"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()
    assert sorted(p.name for p in carpeta_trabajo.iterdir()) == ["original.pdf"]


def test_si_se_pasa_de_tiempo_tras_escribir_algo_no_queda_la_salida(
    gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def lento(_entrada: Path, salida: Path) -> int:
        salida.write_bytes(b"%PDF-1.7\n")
        raise subprocess.TimeoutExpired("gs", 1)

    gs.accion = lento
    assert _codigo(comprimir, pdf_de_prueba(tamano=4096), carpeta_trabajo) == "tiempo-agotado"
    assert list(carpeta_trabajo.iterdir()) == []


@pytest.mark.parametrize(
    "error", [PermissionError(13, "x"), OSError(8, "Exec format error"), FileNotFoundError()]
)
def test_si_ghostscript_no_se_puede_lanzar_es_desconocido(
    error: OSError, gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def no_arranca(_entrada: Path, _salida: Path) -> int:
        raise error

    gs.accion = no_arranca
    with pytest.raises(ErrorHerramienta) as excepcion:
        ejecutar_herramienta(comprimir, [pdf_de_prueba(tamano=4096)], carpeta_trabajo, {})
    assert excepcion.value.codigo == "desconocido"
    # Sin la excepción original encadenada: podría llevar la ruta.
    assert excepcion.value.__cause__ is None
    assert excepcion.value.__context__ is None


def test_una_salida_enorme_se_borra_y_se_devuelve_el_original(
    gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    entrada = pdf_de_prueba(tamano=4096)

    def enorme(_entrada: Path, salida: Path) -> int:
        with salida.open("wb") as archivo:
            archivo.write(b"%PDF-1.7\n")
            archivo.write(b"\0" * (8 * 1024 * 1024))
        return 0

    gs.accion = enorme
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()
    assert sorted(p.name for p in carpeta_trabajo.iterdir()) == ["original.pdf"]


def test_un_byte_menos_ya_es_comprimido(
    gs: _Gs, pdf_de_prueba: CrearPdf, pdf_en_bytes: Callable[..., bytes], carpeta_trabajo: Path
) -> None:
    entrada = pdf_de_prueba(tamano=4096)
    gs.accion = lambda _e, s: (s.write_bytes(pdf_en_bytes(4095)), 0)[1]
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso is None
    assert resultado.ruta.stat().st_size == 4095


@pytest.mark.parametrize(
    "cabecera", [b"%PDF", b" %PDF-1.7\n", b"%pdf-1.7\n", b"\xef\xbb\xbf%PDF-1.7\n"]
)
def test_una_salida_casi_pdf_no_se_acepta(
    cabecera: bytes, gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    gs.accion = lambda _e, s: (s.write_bytes(cabecera), 0)[1]
    assert _codigo(comprimir, pdf_de_prueba(tamano=4096), carpeta_trabajo) == "desconocido"
    assert list(carpeta_trabajo.iterdir()) == []


def test_si_la_salida_es_una_carpeta_es_desconocido(
    gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def carpeta(_entrada: Path, salida: Path) -> int:
        salida.mkdir()
        return 0

    gs.accion = carpeta
    assert _codigo(comprimir, pdf_de_prueba(tamano=4096), carpeta_trabajo) == "desconocido"


@pytest.mark.parametrize(
    "nombre",
    ["con espacio", "ñandú-ü", "100%", "%d%s%%", "-sOutputFile=x", "日本語"],
)
def test_las_rutas_raras_llegan_tal_cual_y_la_salida_queda_dentro(
    nombre: str, gs: _Gs, tmp_path: Path
) -> None:
    carpeta = tmp_path / nombre
    carpeta.mkdir()
    entrada = carpeta / f"{nombre}.pdf"
    entrada.write_bytes(_pdf_paginas(1, relleno=b"x" * 4000))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta, {})
    [(argumentos, opciones)] = gs.llamadas
    # Un solo argumento por ruta (sin shell, nada se parte por los espacios) y la entrada,
    # tal cual, detrás de `-f`: un nombre que empieza por «-» no se toma por una opción.
    assert argumentos[-2:] == ["-f", str(entrada)]
    assert opciones.get("shell", False) is False
    assert resultado.ruta == (carpeta / "comprimido.pdf").resolve()
    assert resultado.ruta.parent == carpeta.resolve()


def test_si_no_se_puede_enlazar_copia_el_original(
    gs: _Gs, carpeta_trabajo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrada = carpeta_trabajo / "entrada.pdf"
    entrada.write_bytes(_pdf_paginas(1, relleno=b"y" * 200))
    original = entrada.read_bytes()
    gs.accion = lambda _e, s: (s.write_bytes(_pdf_paginas(1, relleno=b"x" * 10_000)), 0)[1]

    def sin_enlaces(*_: object, **__: object) -> None:
        raise OSError(18, "Invalid cross-device link")

    monkeypatch.setattr(modulo.os, "link", sin_enlaces)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert not os.path.samefile(resultado.ruta, entrada)
    entrada.unlink()
    assert resultado.ruta.read_bytes() == original


def test_con_enlace_el_original_es_el_mismo_archivo(gs: _Gs, carpeta_trabajo: Path) -> None:
    entrada = carpeta_trabajo / "entrada.pdf"
    entrada.write_bytes(_pdf_paginas(1, relleno=b"y" * 200))
    gs.accion = lambda _e, s: (s.write_bytes(_pdf_paginas(1, relleno=b"x" * 10_000)), 0)[1]
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert os.path.samefile(resultado.ruta, entrada)


@pytest.mark.parametrize("nombre", ["original.pdf", "comprimido.pdf"])
def test_una_entrada_con_un_nombre_de_salida_no_se_pierde(
    nombre: str, gs: _Gs, carpeta_trabajo: Path
) -> None:
    entrada = carpeta_trabajo / nombre
    datos = _pdf_paginas(1, relleno=b"y" * 200)
    entrada.write_bytes(datos)
    # gs escribe algo más grande: debe devolverse el original intacto.
    gs.accion = lambda _e, s: (s.write_bytes(_pdf_paginas(1, relleno=b"x" * 10_000)), 0)[1]
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.ruta.read_bytes() == datos
    # Ghostscript nunca escribe sobre la entrada.
    [(argumentos, _)] = gs.llamadas
    [destino] = [a for a in argumentos if a.startswith("-sOutputFile=")]
    assert Path(destino.removeprefix("-sOutputFile=")).resolve() != entrada.resolve()


@pytest.mark.parametrize("nombre", ["original.pdf", "comprimido.pdf"])
def test_una_entrada_con_un_nombre_de_salida_se_comprime_sin_pisarla(
    nombre: str, gs: _Gs, carpeta_trabajo: Path
) -> None:
    entrada = carpeta_trabajo / nombre
    datos = _pdf_paginas(1, relleno=b"y" * 5_000)
    entrada.write_bytes(datos)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso is None
    assert resultado.nombre_sugerido == "comprimido.pdf"
    assert resultado.ruta.read_bytes() == _pdf_paginas(1)
    assert entrada.read_bytes() == datos


@pytest.mark.parametrize(
    "opciones",
    [
        {"nivel": "Media"},
        {"nivel": " media"},
        {"nivel": "media\x00"},
        {"nivel": ["media"]},
        {"nivel": {"valor": "media"}},
        {"nivel": True},
        {"Nivel": "media"},
        {"nivel": "media", "dPDFSETTINGS": "/default"},
        {"nivel": "media", "nivel ": "alta"},
        {"nivel": "alta", "__class__": "x"},
    ],
)
def test_ninguna_variante_de_opciones_raras_llega_a_ghostscript(
    opciones: dict[str, object], gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    assert (
        _codigo(comprimir, pdf_de_prueba(tamano=4096), carpeta_trabajo, opciones)
        == "opciones-no-validas"
    )
    assert gs.llamadas == []


@pytest.mark.parametrize("opciones", [None, [], "alta", 3])
def test_unas_opciones_que_no_son_un_objeto_no_llegan_a_ghostscript(
    opciones: object, gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [pdf_de_prueba(tamano=4096)], carpeta_trabajo, opciones)  # type: ignore[arg-type]
    assert error.value.codigo == "opciones-no-validas"
    assert gs.llamadas == []


@pytest.mark.parametrize(
    "datos",
    [b"", b"MZ\x90\x00" + b"\0" * 400, b"%PDF", b"PK\x03\x04%PDF-1.7\n"],
    ids=["vacio", "exe", "solo-cuatro-bytes", "zip-disfrazado"],
)
def test_lo_que_no_es_un_pdf_no_llega_a_ghostscript(
    datos: bytes, gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    entrada = tmp_path / "documento.pdf"
    entrada.write_bytes(datos)
    assert _codigo(comprimir, entrada, carpeta_trabajo) == "no-es-pdf"
    assert gs.llamadas == []


def test_dos_archivos_no_llegan_a_ghostscript(
    gs: _Gs, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    uno = pdf_de_prueba("uno.pdf")
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [uno, uno], carpeta_trabajo, {})
    assert error.value.codigo == "demasiados-archivos"
    assert gs.llamadas == []


@pytest.mark.parametrize(("extra", "pasa"), [(0, True), (1, False)])
def test_el_tamano_maximo_de_la_ficha_justo_y_un_byte_mas(
    extra: int,
    pasa: bool,
    gs: _Gs,
    pdf_en_bytes: Callable[..., bytes],
    tmp_path: Path,
    carpeta_trabajo: Path,
) -> None:
    limite = comprimir.ficha.limites.tamano_maximo_bytes
    entrada = tmp_path / "grande.pdf"
    # Un PDF válido (la validación lo abre con pikepdf) de exactamente ese tamaño.
    entrada.write_bytes(pdf_en_bytes(limite + extra))
    if pasa:
        ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
        assert len(gs.llamadas) == 1
    else:
        assert _codigo(comprimir, entrada, carpeta_trabajo) == "demasiado-grande"
        assert gs.llamadas == []


def test_un_pdf_con_mas_paginas_que_el_limite_no_llega_a_ghostscript(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    entrada = tmp_path / "largo.pdf"
    entrada.write_bytes(_pdf_paginas(comprimir.ficha.limites.paginas_maximas + 1))
    assert _codigo(comprimir, entrada, carpeta_trabajo) == "demasiadas-paginas"
    assert gs.llamadas == []


def test_el_tiempo_de_ghostscript_no_pasa_del_de_un_trabajo() -> None:
    # Si gs pudiera durar más que el trabajo, el servidor lo mataría antes y el código sería el
    # mismo, pero sin borrar la salida a medias desde la herramienta.
    assert Config(carpeta_trabajos=Path.cwd().resolve()).tiempo_maximo_s > modulo.tiempo_maximo_s()


@pytest.mark.parametrize(
    ("plazo", "minimo", "maximo"), [(300, 285, 290), (60, 45, 50), (4, 1.5, 2)]
)
def test_el_tiempo_de_ghostscript_sale_del_tiempo_del_trabajo(
    plazo: float,
    minimo: float,
    maximo: float,
    gs: _Gs,
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # El proceso del trabajo fija el plazo con el tiempo máximo configurado; gs para antes.
    monkeypatch.setattr(plazo_modulo, "_fin", None)
    plazo_modulo.fijar_plazo(plazo)
    ejecutar_herramienta(comprimir, [pdf_de_prueba(tamano=4096)], carpeta_trabajo, {})
    [(_, opciones)] = gs.llamadas
    assert minimo <= opciones["timeout"] <= maximo


# --- Por la API, con un gs falso en el PATH -------------------------------------------------------

con_landlock = version_landlock() >= 1

_GS_FALSO = r"""
import json, sys, time
from pathlib import Path

# Un PDF válido de una página que ocupa exactamente `tamano` bytes (relleno con «r»).
def pdf_de(tamano):
    def construir(relleno):
        objetos = (
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        )
        partes = bytearray(b"%PDF-1.4\n%" + b"r" * relleno + b"\n")
        offsets = []
        for numero, objeto in enumerate(objetos, start=1):
            offsets.append(len(partes))
            partes += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
        inicio = len(partes)
        partes += b"xref\n0 4\n0000000000 65535 f \n"
        for offset in offsets:
            partes += b"%010d 00000 n \n" % offset
        partes += b"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % inicio
        return bytes(partes)
    # Si `tamano` no llega al mínimo, sale el mínimo (más grande que lo pedido).
    relleno = max(tamano - len(construir(0)), 0)
    datos = construir(relleno)
    while len(datos) > tamano and relleno > 0:
        relleno -= 1
        datos = construir(relleno)
    return datos + b"\n" * (tamano - len(datos))

aqui = Path(__file__).resolve().parent
conf = json.loads((aqui / "comportamiento.json").read_text(encoding="utf-8"))
argumentos = sys.argv[1:]
with open(aqui / "llamadas.jsonl", "a", encoding="utf-8") as registro:
    registro.write(json.dumps(argumentos) + "\n")
salida = Path(next(a for a in argumentos if a.startswith("-sOutputFile="))
              .removeprefix("-sOutputFile=").replace("%%", "%"))
entrada = Path(argumentos[argumentos.index("-f") + 1])
datos = entrada.read_bytes()
time.sleep(conf.get("espera", 0))
modo = conf["modo"]
if modo == "habla":
    # Como un Ghostscript que escribe errores con trozos del archivo.
    texto = "Error: " + datos.decode("latin-1")
    print(texto)
    print(texto, file=sys.stderr)
    modo = "reduce"
if modo == "reduce":
    salida.write_bytes(pdf_de(len(datos) // 2))
elif modo == "crece":
    salida.write_bytes(datos + b"%" + b"c" * len(datos))
elif modo == "vacio":
    salida.write_bytes(b"")
elif modo == "no-pdf":
    salida.write_bytes(b"MZ" + b"\0" * 10)
elif modo == "falla":
    salida.write_bytes(b"%PDF-1.7\n")
    sys.exit(1)
"""


class _GsEnPath:
    """Un `gs` falso en una carpeta que va delante en el `PATH`."""

    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta

    def portarse(self, modo: str, espera: float = 0) -> None:
        (self.carpeta / "comportamiento.json").write_text(
            json.dumps({"modo": modo, "espera": espera}), encoding="utf-8"
        )

    @property
    def llamadas(self) -> list[list[str]]:
        registro = self.carpeta / "llamadas.jsonl"
        if not registro.exists():
            return []
        return [json.loads(linea) for linea in registro.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def gs_en_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_GsEnPath]:
    if con_landlock:
        pytest.skip(
            "Con Landlock el trabajo no puede ejecutar un gs fuera de las rutas del sistema"
        )
    carpeta = tmp_path / "gs-falso"
    carpeta.mkdir()
    guion = carpeta / "gs-falso.py"
    guion.write_text(_GS_FALSO, encoding="utf-8")
    if sys.platform == "win32":
        (carpeta / "gs.bat").write_text(f'@"{sys.executable}" "{guion}" %*\r\n', encoding="utf-8")
    else:
        lanzador = carpeta / "gs"
        lanzador.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{guion}" "$@"\n')
        lanzador.chmod(0o755)
    monkeypatch.setenv("PATH", f"{carpeta}{os.pathsep}{os.environ.get('PATH', '')}")
    falso = _GsEnPath(carpeta)
    falso.portarse("reduce")
    yield falso


def _app(tmp_path: Path, **config: Any) -> TestClient:
    return TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "base", **config)))


def _crear(cliente: TestClient, datos: bytes, opciones: str | None = None) -> str:
    cabeceras = dict(PDF)
    if opciones is not None:
        cabeceras["X-Navaja-Opciones"] = opciones
    respuesta = cliente.post(
        "/api/trabajos", params={"herramienta": "comprimir"}, content=datos, headers=cabeceras
    )
    assert respuesta.status_code == 202, respuesta.text
    return respuesta.json()["id"]


def _seguir(cliente: TestClient, id_trabajo: str, limite_s: float = 60) -> list[dict[str, Any]]:
    """Todos los estados vistos hasta el final (incluido)."""
    vistos: list[dict[str, Any]] = []
    limite = time.monotonic() + limite_s
    while time.monotonic() < limite:
        respuesta = cliente.get(f"/api/trabajos/{id_trabajo}")
        assert respuesta.status_code == 200, respuesta.text
        vistos.append(respuesta.json())
        if vistos[-1]["estado"] in ("terminado", "error"):
            return vistos
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _gestor(cliente: TestClient) -> Any:
    return cliente.app.state.trabajos  # type: ignore[attr-defined]


def _carpetas(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "base").iterdir())


def _archivos(carpeta: Path) -> list[str]:
    """Los archivos de la carpeta del trabajo. En Windows, el Python del gs falso, con el entorno
    mínimo del trabajo, crea una carpeta «%SystemDrive%» en su directorio actual: se ignora."""
    return sorted(p.name for p in carpeta.iterdir() if p.is_file())


def test_api_comprime_y_la_descarga_es_unica(gs_en_path: _GsEnPath, tmp_path: Path) -> None:
    datos = _pdf_paginas(1, relleno=b"z" * 4000)
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, datos)
        vistos = _seguir(cliente, id_trabajo)
        assert {v["estado"] for v in vistos} <= {"en-cola", "procesando", "terminado"}
        assert all(v["aviso"] is None and v["codigo"] is None for v in vistos)
        assert vistos[-1]["estado"] == "terminado"
        # En la carpeta solo queda el resultado y el presupuesto cuenta solo eso.
        assert _archivos(tmp_path / "base" / id_trabajo) == ["comprimido.pdf"]
        assert _gestor(cliente).bytes_apartados == len(datos) // 2

        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
        assert descarga.status_code == 200
        assert 'filename="comprimido.pdf"' in descarga.headers["content-disposition"]
        assert descarga.content.startswith(b"%PDF-1.4\n%rrr")
        assert len(descarga.content) == len(datos) // 2

        assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").status_code == 404
        assert cliente.get(f"/api/trabajos/{id_trabajo}").json() == {
            "codigo": "trabajo-no-encontrado"
        }
        assert _carpetas(tmp_path) == []
        assert _gestor(cliente).bytes_apartados == 0


def test_api_el_aviso_solo_sale_al_terminar_y_se_descarga_el_original(
    gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    gs_en_path.portarse("crece", espera=1.5)
    datos = _pdf_paginas(1, relleno=MARCA.encode())
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, datos)
        vistos = _seguir(cliente, id_trabajo)
        assert any(v["estado"] == "procesando" for v in vistos)
        assert all(v["aviso"] is None for v in vistos[:-1])
        assert (vistos[-1]["estado"], vistos[-1]["aviso"]) == ("terminado", "original-devuelto")
        # La entrada se ha ido: queda el original (un enlace, no una copia) y el presupuesto
        # cuenta lo que ocupa.
        assert _archivos(tmp_path / "base" / id_trabajo) == ["original.pdf"]
        assert _gestor(cliente).bytes_apartados == len(datos)

        descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
        assert descarga.content == datos
        assert 'filename="original.pdf"' in descarga.headers["content-disposition"]
        assert cliente.get(f"/api/trabajos/{id_trabajo}").status_code == 404
        assert _carpetas(tmp_path) == []
        assert _gestor(cliente).bytes_apartados == 0


@pytest.mark.parametrize("modo", ["vacio", "no-pdf", "falla"])
def test_api_si_gs_falla_el_trabajo_acaba_en_error_y_no_deja_nada(
    modo: str, gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    gs_en_path.portarse(modo)
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, _pdf_paginas(1, relleno=b"z" * 4000))
        final = _seguir(cliente, id_trabajo)[-1]
        assert (final["estado"], final["codigo"], final["aviso"]) == ("error", "desconocido", None)
        assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").status_code == 409
        assert _carpetas(tmp_path) == []
        assert _gestor(cliente).bytes_apartados == 0
    assert len(gs_en_path.llamadas) == 1


def test_api_si_gs_se_pasa_del_tiempo_del_trabajo_es_tiempo_agotado(
    gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    gs_en_path.portarse("reduce", espera=6)
    with _app(tmp_path, tiempo_maximo_s=2) as cliente:
        id_trabajo = _crear(cliente, _pdf_paginas(1, relleno=b"z" * 4000))
        final = _seguir(cliente, id_trabajo, limite_s=30)[-1]
        assert (final["estado"], final["codigo"], final["aviso"]) == (
            "error",
            "tiempo-agotado",
            None,
        )
        assert _gestor(cliente).bytes_apartados == 0


@pytest.mark.parametrize(
    ("cabecera", "ajuste"),
    [
        (None, "/ebook"),
        ('{"nivel": "baja"}', "/printer"),
        ('{"nivel": "\\u0061lta"}', "/screen"),
        ("{}", "/ebook"),
    ],
)
def test_api_el_nivel_elegido_llega_a_gs(
    cabecera: str | None, ajuste: str, gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, _pdf_paginas(1, relleno=b"z" * 4000), cabecera)
        assert _seguir(cliente, id_trabajo)[-1]["estado"] == "terminado"
    [argumentos] = gs_en_path.llamadas
    assert f"-dPDFSETTINGS={ajuste}" in argumentos
    assert "-dSAFER" in argumentos


@pytest.mark.parametrize(
    "cabecera",
    [
        '{"nivel": "media", "extra": 1}',
        '{"nivel": "maxima"}',
        '{"nivel": null}',
        '{"nivel": "media", "nivel": "maxima"}',
    ],
)
def test_api_unas_opciones_no_validas_no_lanzan_gs(
    cabecera: str, gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, _pdf_paginas(1, relleno=b"z" * 4000), cabecera)
        final = _seguir(cliente, id_trabajo)[-1]
        assert (final["estado"], final["codigo"]) == ("error", "opciones-no-validas")
    assert gs_en_path.llamadas == []


@pytest.mark.parametrize("cabecera", ['["alta"]', '"alta"', "nivel=alta", "{", "null"])
def test_api_unas_opciones_que_no_son_un_objeto_se_rechazan_al_subir(
    cabecera: str, gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    with _app(tmp_path) as cliente:
        respuesta = cliente.post(
            "/api/trabajos",
            params={"herramienta": "comprimir"},
            content=_pdf_paginas(1),
            headers={**PDF, "X-Navaja-Opciones": cabecera},
        )
        assert (respuesta.status_code, respuesta.json()) == (400, {"codigo": "opciones-no-validas"})
        assert _carpetas(tmp_path) == []
    assert gs_en_path.llamadas == []


def test_api_lo_que_no_es_pdf_acaba_en_error_sin_lanzar_gs(
    gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    with _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, b"MZ\x90\x00" + b"\0" * 1000)
        final = _seguir(cliente, id_trabajo)[-1]
        assert (final["estado"], final["codigo"]) == ("error", "no-es-pdf")
        assert _carpetas(tmp_path) == []
    assert gs_en_path.llamadas == []


def test_api_dos_subidas_iguales_son_dos_trabajos_independientes(
    gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    datos = _pdf_paginas(1, relleno=b"z" * 4000)
    with _app(tmp_path) as cliente:
        uno, otro = _crear(cliente, datos), _crear(cliente, datos)
        assert uno != otro
        for id_trabajo in (uno, otro):
            assert _seguir(cliente, id_trabajo)[-1]["estado"] == "terminado"
        assert cliente.get(f"/api/trabajos/{uno}/resultado").status_code == 200
        # Descargar uno no toca el otro.
        assert cliente.get(f"/api/trabajos/{otro}").json()["estado"] == "terminado"
        assert cliente.get(f"/api/trabajos/{otro}/resultado").status_code == 200
        assert _carpetas(tmp_path) == []
    assert len(gs_en_path.llamadas) == 2


@pytest.mark.parametrize(("extra", "estado"), [(0, 202), (1, 413)])
def test_api_el_tamano_maximo_justo_y_un_byte_mas(
    extra: int, estado: int, gs_en_path: _GsEnPath, tmp_path: Path
) -> None:
    limite = comprimir.ficha.limites.tamano_maximo_bytes
    base = _pdf_paginas(1)
    datos = base + b"\n" * (limite + extra - len(base))
    with _app(tmp_path) as cliente:
        respuesta = cliente.post(
            "/api/trabajos", params={"herramienta": "comprimir"}, content=datos, headers=PDF
        )
        assert respuesta.status_code == estado
        if estado == 202:
            assert _seguir(cliente, respuesta.json()["id"])[-1]["estado"] == "terminado"
        else:
            assert respuesta.json() == {"codigo": "demasiado-grande"}
            assert _carpetas(tmp_path) == []
            assert gs_en_path.llamadas == []


def test_api_ni_la_salida_de_gs_ni_el_contenido_llegan_a_los_registros(
    gs_en_path: _GsEnPath,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    gs_en_path.portarse("habla")
    with caplog.at_level(logging.DEBUG), _app(tmp_path) as cliente:
        id_trabajo = _crear(cliente, _pdf_paginas(1, relleno=MARCA.encode()))
        assert _seguir(cliente, id_trabajo)[-1]["estado"] == "terminado"
        cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    salida, errores = capfd.readouterr()
    # Los registros del servidor (no los del cliente de pruebas, httpx2, que lleva las URL).
    servidor = " | ".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx2", "httpcore2"))
    )
    for texto in (salida, errores, servidor):
        assert MARCA not in texto
        assert "Error:" not in texto
        assert id_trabajo not in texto
    # Lo que sí se registra: la herramienta y el resultado.
    assert "herramienta=comprimir" in servidor


# --- Con Ghostscript de verdad -------------------------------------------------------------------


def _pdf_cifrado() -> bytes:
    """Un PDF con diccionario /Encrypt (RC4, revisión 2) y claves que no corresponden a ninguna
    contraseña vacía: Ghostscript no puede abrirlo sin contraseña."""
    o = bytes(range(32))
    u = bytes(range(32, 64))
    cifrado = b"<< /Filter /Standard /V 1 /R 2 /O <%s> /U <%s> /P -4 >>" % (
        o.hex().encode(),
        u.hex().encode(),
    )
    base = _pdf_paginas(1)
    return base.replace(
        b"trailer\n<< /Size 4 /Root 1 0 R >>",
        b"trailer\n<< /Size 4 /Root 1 0 R /Encrypt " + cifrado + b" /ID [<00> <00>] >>",
    )


def test_un_pdf_protegido_con_contrasena_no_llega_a_ghostscript(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    # Desde la tarea 11, la validación común lo rechaza antes de lanzar nada.
    entrada = tmp_path / "protegido.pdf"
    entrada.write_bytes(_pdf_cifrado())
    assert _codigo(comprimir, entrada, carpeta_trabajo) == "pdf-protegido"
    assert gs.llamadas == []
    assert list(carpeta_trabajo.iterdir()) == []


@pytest.mark.usefixtures("ghostscript")
def test_con_gs_cientos_de_paginas_se_comprimen_a_tiempo(tmp_path: Path) -> None:
    entrada = tmp_path / "largo.pdf"
    entrada.write_bytes(_pdf_paginas(comprimir.ficha.limites.paginas_maximas))
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    inicio = time.monotonic()
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta, {"nivel": "alta"})
    assert time.monotonic() - inicio < 60
    assert resultado.ruta.read_bytes().startswith(b"%PDF-")


@pytest.mark.usefixtures("ghostscript")
@pytest.mark.parametrize("nombre", ["con espacio ñ", "100%d%s", "-sOutputFile=x"])
def test_con_gs_rutas_raras_dan_un_solo_archivo_de_salida(nombre: str, tmp_path: Path) -> None:
    carpeta = tmp_path / nombre
    carpeta.mkdir()
    entrada = carpeta / f"{nombre}.pdf"
    entrada.write_bytes(_pdf_paginas(3, relleno=b"x" * 20_000))
    with contextlib.suppress(ErrorHerramienta):
        ejecutar_herramienta(comprimir, [entrada], carpeta, {"nivel": "alta"})
    # Ni un archivo por página («%d») ni nada fuera de la carpeta.
    nombres = sorted(p.name for p in carpeta.iterdir())
    assert set(nombres) <= {entrada.name, "comprimido.pdf", "original.pdf"}
    assert sorted(p.name for p in tmp_path.iterdir()) == [nombre]
