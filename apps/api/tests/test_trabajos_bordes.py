"""Intentos de romper el sistema de trabajos: cuerpos que mienten, subidas cortadas, opciones
raras, ids extraños, descargas dobles, caducidad en pleno proceso y procesos que se quedan vivos.

Algunas peticiones se hacen a nivel ASGI (sin httpx2) para poder mandar un `Content-Length` que
no coincide con el cuerpo, cortar la subida a medias o mantener dos subidas a la vez.
"""

import asyncio
import json
import logging
import multiprocessing
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.main import crear_app
from navaja_api.trabajos.cola import ColaEnMemoria
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.gestor import GestorTrabajos
from navaja_api.trabajos.limpieza import es_id, nuevo_id

CrearPdf = Callable[..., Path]

LIMITE = 64 * 1024
PDF = {"Content-Type": "application/pdf"}
URL = "/api/trabajos?herramienta=ejemplo-servidor"
CONSULTA = b"herramienta=ejemplo-servidor"
SECRETO = "valor-secreto-ñ-4471"
CONTENIDO = b"MARCA-DE-CONTENIDO-9925"
LENTO = "import time; time.sleep(60)"


# --- Utilidades ---------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _sin_procesos_hijos() -> Iterator[None]:
    """Tras cada caso no queda vivo ningún proceso de trabajo."""
    yield
    limite = time.monotonic() + 10
    while multiprocessing.active_children() and time.monotonic() < limite:
        time.sleep(0.05)
    assert multiprocessing.active_children() == []


@pytest.fixture
def base(tmp_path: Path) -> Path:
    return tmp_path / "trabajos"


def _cliente(base: Path, **opciones: Any) -> TestClient:
    opciones.setdefault("tamano_maximo_bytes", LIMITE)
    return TestClient(crear_app(Config(carpeta_trabajos=base, **opciones)))


@pytest.fixture
def cliente(base: Path) -> Iterator[TestClient]:
    with _cliente(base, capacidad_cola=3) as cliente:
        yield cliente


@pytest.fixture
def pdf(pdf_de_prueba: CrearPdf) -> bytes:
    return pdf_de_prueba(tamano=4096).read_bytes()


def _gestor(cliente: TestClient) -> GestorTrabajos:
    return cliente.app.state.trabajos  # type: ignore[attr-defined]


def _carpetas(base: Path) -> list[Path]:
    if not base.exists():
        return []
    return [entrada for entrada in base.iterdir() if es_id(entrada.name)]


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, object]:
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado.get("estado") in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _esperar(condicion: Callable[[], bool], segundos: float = 30) -> None:
    limite = time.monotonic() + segundos
    while not condicion():
        if time.monotonic() > limite:
            raise AssertionError("La condición no se cumplió a tiempo")
        time.sleep(0.05)


def _hacer_lentos(cliente: TestClient, monkeypatch: pytest.MonkeyPatch, codigo: str) -> None:
    """Los trabajos nuevos ejecutan `codigo` en su proceso en vez de la herramienta.

    El cambio se hace justo al encolar, antes de que el trabajador pueda recogerlo (no hay
    ningún `await` entre medias).
    """
    gestor = _gestor(cliente)
    original = gestor.encolar

    def encolar(*argumentos: Any, **nombrados: Any) -> Trabajo:
        trabajo = original(*argumentos, **nombrados)
        trabajo.funcion = partial(exec, codigo)
        trabajo.argumentos = ()
        return trabajo

    monkeypatch.setattr(gestor, "encolar", encolar)


def _registros(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(
        f"{r.name} {r.getMessage()}"
        for r in caplog.records
        if not r.name.startswith(("httpx2", "httpcore2"))
    )


# Petición ASGI a mano ---------------------------------------------------------------------------

Mensaje = dict[str, object] | Callable[[], Awaitable[dict[str, object]]]


def _trozo(datos: bytes, *, mas: bool = True) -> dict[str, object]:
    return {"type": "http.request", "body": datos, "more_body": mas}


DESCONEXION: dict[str, object] = {"type": "http.disconnect"}


@dataclass
class Respuesta:
    estado: int | None = None
    cabeceras: dict[str, str] = field(default_factory=dict)
    cuerpo: bytes = b""


async def _asgi(
    app: Any,
    metodo: str,
    ruta: str,
    *,
    consulta: bytes = b"",
    cabeceras: tuple[tuple[str, str], ...] = (),
    mensajes: tuple[Mensaje, ...] = (),
    fallar_al_enviar_cuerpo: bool = False,
) -> Respuesta:
    pendientes = list(mensajes)
    respuesta = Respuesta()

    async def receive() -> dict[str, object]:
        if pendientes:
            mensaje = pendientes.pop(0)
            return await mensaje() if callable(mensaje) else mensaje
        await anyio.sleep_forever()
        raise AssertionError  # pragma: no cover

    async def send(mensaje: dict[str, Any]) -> None:
        if mensaje["type"] == "http.response.start":
            respuesta.estado = mensaje["status"]
            respuesta.cabeceras = {k.decode(): v.decode() for k, v in mensaje["headers"]}
        elif mensaje["type"] == "http.response.body":
            if fallar_al_enviar_cuerpo and mensaje.get("body"):
                # El cliente ha cerrado la conexión a mitad de la descarga.
                raise OSError("conexión cerrada")
            respuesta.cuerpo += mensaje.get("body", b"")

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": metodo,
        "scheme": "http",
        "path": ruta,
        "raw_path": ruta.encode(),
        "query_string": consulta,
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in cabeceras],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    await app(scope, receive, send)
    return respuesta


def _subir_asgi(
    cliente: TestClient,
    mensajes: tuple[Mensaje, ...],
    *,
    longitud: str | None = None,
) -> Respuesta:
    cabeceras = [("content-type", "application/pdf")]
    if longitud is not None:
        cabeceras.append(("content-length", longitud))
    return cliente.portal.call(
        partial(
            _asgi,
            cliente.app,
            "POST",
            "/api/trabajos",
            consulta=CONSULTA,
            cabeceras=tuple(cabeceras),
            mensajes=mensajes,
        )
    )


# --- Content-Length que miente ------------------------------------------------------------------


def test_un_content_length_pequeno_no_evita_el_corte(cliente: TestClient, base: Path) -> None:
    trozos = tuple(_trozo(b"%PDF-" + b"x" * 1019) for _ in range(LIMITE // 1024 + 2))
    respuesta = _subir_asgi(cliente, (*trozos, _trozo(b"", mas=False)), longitud="100")
    assert respuesta.estado == 413
    assert respuesta.cuerpo == b'{"codigo":"demasiado-grande"}'
    assert _carpetas(base) == []
    assert _gestor(cliente)._reservas == {}


@pytest.mark.parametrize("longitud", ["0", "-1", "abc", "1e3", ""])
def test_un_content_length_falso_cuenta_los_bytes_reales(
    cliente: TestClient, pdf: bytes, longitud: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        respuesta = _subir_asgi(cliente, (_trozo(pdf, mas=False),), longitud=longitud)
        assert respuesta.estado == 202
        id_trabajo = json.loads(respuesta.cuerpo)["id"]
        assert _esperar_fin(cliente, id_trabajo)["estado"] == "terminado"
    assert f"tamano={len(pdf)} " in _registros(caplog)
    assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").content == pdf


def test_un_content_length_grande_se_rechaza_sin_crear_carpeta(
    cliente: TestClient, base: Path
) -> None:
    respuesta = _subir_asgi(cliente, (_trozo(b"%PDF-1.4", mas=False),), longitud=str(LIMITE + 1))
    assert respuesta.estado == 413
    assert _carpetas(base) == []


# --- Límite exacto sin Content-Length ----------------------------------------------------------


def _por_trozos(datos: bytes) -> Iterator[bytes]:
    for inicio in range(0, len(datos), 1000):
        yield datos[inicio : inicio + 1000]


def test_justo_en_el_limite_por_trozos_se_admite(
    cliente: TestClient, pdf_de_prueba: CrearPdf
) -> None:
    pdf = pdf_de_prueba(tamano=LIMITE).read_bytes()
    respuesta = cliente.post(URL, content=_por_trozos(pdf), headers=PDF)
    assert "content-length" not in respuesta.request.headers
    assert respuesta.status_code == 202
    assert _esperar_fin(cliente, respuesta.json()["id"])["estado"] == "terminado"


def test_un_byte_por_encima_por_trozos_se_rechaza(
    cliente: TestClient, base: Path, pdf_de_prueba: CrearPdf
) -> None:
    pdf = pdf_de_prueba(tamano=LIMITE + 1).read_bytes()
    respuesta = cliente.post(URL, content=_por_trozos(pdf), headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (413, {"codigo": "demasiado-grande"})
    assert _carpetas(base) == []


def test_un_byte_por_encima_con_content_length_se_rechaza(
    cliente: TestClient, base: Path, pdf_de_prueba: CrearPdf
) -> None:
    pdf = pdf_de_prueba(tamano=LIMITE + 1).read_bytes()
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (413, {"codigo": "demasiado-grande"})
    assert _carpetas(base) == []


# --- Subidas cortadas --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mensajes",
    [
        (DESCONEXION,),
        (_trozo(b"%PDF-1.4\n" + CONTENIDO), DESCONEXION),
        (_trozo(b"%PDF-1.4\n"), _trozo(b"x" * 4096), DESCONEXION),
    ],
    ids=["sin-cuerpo", "un-trozo", "varios-trozos"],
)
def test_una_subida_cortada_no_deja_nada(
    cliente: TestClient,
    base: Path,
    pdf: bytes,
    mensajes: tuple[Mensaje, ...],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        respuesta = _subir_asgi(cliente, mensajes)
    assert respuesta.estado == 400
    assert _carpetas(base) == []
    assert _gestor(cliente)._reservas == {}
    assert CONTENIDO.decode() not in _registros(caplog)
    # El hueco no se ha perdido: siguen cabiendo los tres trabajos de la cola.
    for _ in range(3):
        assert cliente.post(URL, content=pdf, headers=PDF).status_code == 202


def test_una_subida_a_medias_no_se_puede_consultar_ni_descargar(
    cliente: TestClient, base: Path, pdf: bytes
) -> None:
    async def escenario() -> tuple[list[Respuesta], Respuesta]:
        seguir = anyio.Event()
        consultas: list[Respuesta] = []

        async def esperar() -> dict[str, object]:
            await seguir.wait()
            return _trozo(pdf[100:], mas=False)

        resultado: list[Respuesta] = []

        async def subir() -> None:
            resultado.append(
                await _asgi(
                    cliente.app,
                    "POST",
                    "/api/trabajos",
                    consulta=CONSULTA,
                    cabeceras=(("content-type", "application/pdf"),),
                    mensajes=(_trozo(pdf[:100]), esperar),
                )
            )

        async with anyio.create_task_group() as grupo:
            grupo.start_soon(subir)
            while not _carpetas(base):
                await anyio.sleep(0.01)
            id_a_medias = _carpetas(base)[0].name
            for ruta in (f"/api/trabajos/{id_a_medias}", f"/api/trabajos/{id_a_medias}/resultado"):
                consultas.append(await _asgi(cliente.app, "GET", ruta))
            seguir.set()
        return consultas, resultado[0]

    consultas, subida = cliente.portal.call(escenario)
    assert [c.estado for c in consultas] == [404, 404]
    assert all(c.cuerpo == b'{"codigo":"trabajo-no-encontrado"}' for c in consultas)
    assert subida.estado == 202


def test_con_la_cola_ocupada_por_una_subida_otra_recibe_cola_llena(base: Path, pdf: bytes) -> None:
    with _cliente(base, capacidad_cola=1) as cliente:

        async def escenario() -> tuple[Respuesta, Respuesta]:
            seguir = anyio.Event()
            primera: list[Respuesta] = []

            async def esperar() -> dict[str, object]:
                await seguir.wait()
                return _trozo(pdf[100:], mas=False)

            async def subir_lenta() -> None:
                primera.append(
                    await _asgi(
                        cliente.app,
                        "POST",
                        "/api/trabajos",
                        consulta=CONSULTA,
                        cabeceras=(("content-type", "application/pdf"),),
                        mensajes=(_trozo(pdf[:100]), esperar),
                    )
                )

            async with anyio.create_task_group() as grupo:
                grupo.start_soon(subir_lenta)
                while not _carpetas(base):
                    await anyio.sleep(0.01)
                segunda = await _asgi(
                    cliente.app,
                    "POST",
                    "/api/trabajos",
                    consulta=CONSULTA,
                    cabeceras=(("content-type", "application/pdf"),),
                    mensajes=(_trozo(pdf, mas=False),),
                )
                seguir.set()
            return primera[0], segunda

        primera, segunda = cliente.portal.call(escenario)
        # La primera subida ocupaba el único hueco cuando empezó la segunda.
        assert segunda.estado == 503
        assert primera.estado == 202


# --- Opciones raras ---------------------------------------------------------------------------


def _crear(cliente: TestClient, pdf: bytes, opciones: str) -> Any:
    # La cabecera viaja en bytes; el servidor la lee como latin-1 (lo que hace Starlette).
    return cliente.post(
        URL, content=pdf, headers={**PDF, "X-Navaja-Opciones": opciones.encode("utf-8")}
    )


@pytest.mark.parametrize(
    "opciones",
    [
        '{"a":"' + "x" * (2048 - 8) + '"}',
        # 2048 bytes en UTF-8, que el servidor lee como 2048 caracteres latin-1.
        '{"a":"' + "ñ" * ((2048 - 8) // 2) + '"}',
        '{"":' * 409 + "1" + "}" * 409,
        '{"":' + "[" * 1021 + "]" * 1021 + "}",
        '{"a": NaN, "b": Infinity}',
        '{"a": 1, "a": 2}',
        '{"__proto__": {"x": 1}, "__class__": 1}',
        '{"a": ' + "9" * 2000 + "}",
    ],
    ids=[
        "2048-justo",
        "2048-multibyte",
        "anidado",
        "muy-anidado",
        "nan",
        "repetida",
        "proto",
        "num",
    ],
)
def test_unas_opciones_raras_que_son_un_objeto_acaban_en_opciones_no_validas(
    cliente: TestClient, base: Path, pdf: bytes, opciones: str
) -> None:
    assert len(opciones) <= 2048
    respuesta = _crear(cliente, pdf, opciones)
    assert respuesta.status_code == 202
    estado = _esperar_fin(cliente, respuesta.json()["id"])
    assert (estado["estado"], estado["codigo"]) == ("error", "opciones-no-validas")
    assert _carpetas(base) == []


@pytest.mark.parametrize(
    "opciones",
    ['{"a":"' + "x" * (2049 - 8) + '"}', "", "null", "1", "true", "  ", "{'a': 1}", "{,}"],
    ids=["2049", "vacio", "null", "numero", "bool", "espacios", "comillas-simples", "coma"],
)
def test_unas_opciones_que_no_valen_se_rechazan_sin_crear_carpeta(
    cliente: TestClient, base: Path, pdf: bytes, opciones: str
) -> None:
    respuesta = _crear(cliente, pdf, opciones)
    assert (respuesta.status_code, respuesta.json()) == (400, {"codigo": "opciones-no-validas"})
    assert _carpetas(base) == []


def test_las_opciones_vacias_valen(cliente: TestClient, pdf: bytes) -> None:
    respuesta = _crear(cliente, pdf, "{}")
    assert _esperar_fin(cliente, respuesta.json()["id"])["estado"] == "terminado"


# --- Ids con formas extrañas ------------------------------------------------------------------


@pytest.mark.parametrize(
    "id_trabajo",
    [
        "..",
        "%2e%2e",
        "a" * 43 + "%0A",
        "a" * 43 + "%00",
        "ñ" * 43,
        "a" * 42 + ".",
        "a" * 42 + "%20",
        "a" * 21 + "%2F" + "a" * 21,
        "..%5C" + "a" * 38,
        "a" * 10000,
    ],
)
def test_un_id_con_forma_extrana_es_trabajo_no_encontrado(
    cliente: TestClient, id_trabajo: str
) -> None:
    for sufijo in ("", "/resultado"):
        respuesta = cliente.get(f"/api/trabajos/{id_trabajo}{sufijo}")
        assert respuesta.status_code == 404
        # Nunca un 500 ni una ruta en la respuesta.
        assert "trabajos" not in respuesta.text.replace("/api/trabajos", "")


def test_un_id_casi_igual_al_de_un_trabajo_no_lo_encuentra(cliente: TestClient, pdf: bytes) -> None:
    id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
    _esperar_fin(cliente, id_trabajo)
    for parecido in (
        id_trabajo.swapcase(),
        id_trabajo[:-1] + ("A" if id_trabajo[-1] != "A" else "B"),
        id_trabajo + "a",
        id_trabajo[1:],
        f" {id_trabajo}",
    ):
        if parecido == id_trabajo:
            continue
        assert cliente.get(f"/api/trabajos/{parecido}/resultado").status_code == 404
    # Ninguna búsqueda fallida lo ha consumido.
    assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").status_code == 200


# --- Cuerpos raros ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cuerpo", "esperado"),
    [
        (b"%PDF-", "pdf-danado"),
        (b" %PDF-1.4\n", "no-es-pdf"),
        (b"\x00%PDF-1.4\n", "no-es-pdf"),
        (b"%pdf-1.4\n", "no-es-pdf"),
        (b"%", "no-es-pdf"),
        (b"\xef\xbb\xbf%PDF-1.4\n", "no-es-pdf"),
    ],
    ids=["solo-cabecera", "espacio-delante", "nulo-delante", "minusculas", "un-byte", "bom"],
)
def test_la_cabecera_pdf_se_exige_en_el_byte_cero(
    cliente: TestClient, base: Path, cuerpo: bytes, esperado: str
) -> None:
    respuesta = cliente.post(URL, content=cuerpo, headers=PDF)
    assert respuesta.status_code == 202
    estado = _esperar_fin(cliente, respuesta.json()["id"])
    assert (estado["codigo"] or estado["estado"]) == esperado


def test_un_pdf_truncado_que_no_se_puede_reparar_es_pdf_danado(
    cliente: TestClient, pdf: bytes
) -> None:
    """Cortado por la mitad, al PDF de las pruebas (relleno al principio) solo le queda la
    cabecera y el comentario: qpdf no encuentra nada que reparar."""
    respuesta = cliente.post(URL, content=pdf[: len(pdf) // 2], headers=PDF)
    assert _esperar_fin(cliente, respuesta.json()["id"])["codigo"] == "pdf-danado"


@pytest.mark.parametrize(
    ("tipo", "estado"),
    [
        ("application/pdf; charset=binary", 202),
        ("APPLICATION/PDF", 202),
        ("  application/pdf  ", 202),
        ("application/pdf, text/html", 415),
        ("application/pdfx", 415),
        ("application/x-pdf", 415),
        ("text/html; application/pdf", 415),
    ],
)
def test_variantes_del_tipo(cliente: TestClient, pdf: bytes, tipo: str, estado: int) -> None:
    assert cliente.post(URL, content=pdf, headers={"Content-Type": tipo}).status_code == estado


# --- Descargas -------------------------------------------------------------------------------


def _terminado(cliente: TestClient, pdf: bytes) -> str:
    id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
    assert _esperar_fin(cliente, id_trabajo)["estado"] == "terminado"
    return id_trabajo


def test_dos_descargas_a_la_vez_solo_una_recibe_el_archivo(
    cliente: TestClient, base: Path, pdf: bytes
) -> None:
    id_trabajo = _terminado(cliente, pdf)
    ruta = f"/api/trabajos/{id_trabajo}/resultado"

    async def escenario() -> list[Respuesta]:
        respuestas: list[Respuesta] = []

        async def bajar() -> None:
            respuestas.append(await _asgi(cliente.app, "GET", ruta))

        async with anyio.create_task_group() as grupo:
            for _ in range(5):
                grupo.start_soon(bajar)
        return respuestas

    respuestas = cliente.portal.call(escenario)
    assert sorted(r.estado for r in respuestas) == [200, 404, 404, 404, 404]
    assert [r.cuerpo for r in respuestas if r.estado == 200] == [pdf]
    assert _carpetas(base) == []


def test_head_no_consume_la_descarga(cliente: TestClient, pdf: bytes) -> None:
    id_trabajo = _terminado(cliente, pdf)
    assert cliente.head(f"/api/trabajos/{id_trabajo}/resultado").status_code == 405
    assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").content == pdf


def test_una_peticion_con_range_no_gasta_la_descarga_en_un_trozo(
    cliente: TestClient, pdf: bytes
) -> None:
    id_trabajo = _terminado(cliente, pdf)
    respuesta = cliente.get(f"/api/trabajos/{id_trabajo}/resultado", headers={"Range": "bytes=0-9"})
    assert respuesta.status_code == 200
    assert respuesta.content == pdf


def test_una_descarga_cortada_no_se_repite_y_la_carpeta_se_borra_en_el_momento(
    base: Path, pdf: bytes
) -> None:
    # Con la caducidad y la limpieza lejos: lo borra la propia descarga.
    with _cliente(base) as cliente:
        id_trabajo = _terminado(cliente, pdf)
        ruta = f"/api/trabajos/{id_trabajo}/resultado"
        # El fallo no sale de la app (lo recoge `CapturarErrores`): la respuesta, ya empezada,
        # se queda a medias, sin una segunda encima.
        cortada = cliente.portal.call(
            partial(_asgi, cliente.app, "GET", ruta, fallar_al_enviar_cuerpo=True)
        )
        assert (cortada.estado, cortada.cuerpo) == (200, b"")
        assert cliente.get(ruta).status_code == 404
        assert _carpetas(base) == []
        assert _gestor(cliente).obtener(id_trabajo) is None


# --- Procesos: tiempo máximo, caducidad y apagado ------------------------------------------------


def test_al_pasarse_del_tiempo_el_trabajo_acaba_en_error_y_no_deja_nada(
    base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO), _cliente(base, tiempo_maximo_s=1.5) as cliente:
        _hacer_lentos(cliente, monkeypatch, LENTO)
        id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
        estado = _esperar_fin(cliente, id_trabajo)
        assert (estado["estado"], estado["codigo"]) == ("error", "tiempo-agotado")
        assert _carpetas(base) == []
        assert multiprocessing.active_children() == []
    assert "resultado=tiempo-agotado" in _registros(caplog)


def test_si_caduca_durante_el_proceso_se_mata_y_se_borra(
    base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Con 3 s de caducidad, la cola rechazaría el trabajo por no poder terminarlo a tiempo
    # (`caduca_antes_de_terminar`); aquí se prueba la red de debajo, por si esa cuenta fallara.
    monkeypatch.setattr(GestorTrabajos, "caduca_antes_de_terminar", lambda *_: False)
    with _cliente(base, caducidad_s=3, intervalo_limpieza_s=0.2) as cliente:
        _hacer_lentos(cliente, monkeypatch, LENTO)
        id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
        _esperar(
            lambda: cliente.get(f"/api/trabajos/{id_trabajo}").json().get("estado") == "procesando"
        )
        _esperar(lambda: cliente.get(f"/api/trabajos/{id_trabajo}").status_code == 404, 15)
        _esperar(lambda: multiprocessing.active_children() == [], 10)
        _esperar(lambda: _carpetas(base) == [], 10)
        # El hueco vuelve a estar libre.
        assert _gestor(cliente).hay_sitio()


def test_al_apagar_con_trabajos_en_marcha_no_quedan_procesos_ni_carpetas(
    base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _cliente(base, simultaneos=2) as cliente:
        _hacer_lentos(cliente, monkeypatch, LENTO)
        ids = [cliente.post(URL, content=pdf, headers=PDF).json()["id"] for _ in range(3)]
        _esperar(
            lambda: (
                sum(cliente.get(f"/api/trabajos/{i}").json()["estado"] == "procesando" for i in ids)
                == 2
            )
        )
    assert multiprocessing.active_children() == []
    assert _carpetas(base) == []


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="En Windows no hay grupos de procesos: solo se mata el proceso del trabajo.",
)
def test_al_pasarse_del_tiempo_tampoco_quedan_vivos_los_nietos(tmp_path: Path) -> None:
    # Dentro de la carpeta del trabajo: Landlock no le deja escribir en otro sitio.
    marca = tmp_path / "trabajo" / "nieto-sigue-vivo"
    nieto = f"import time, pathlib; time.sleep(4); pathlib.Path({str(marca)!r}).write_text('x')"
    codigo = (
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', {nieto!r}])\n"
        "time.sleep(60)\n"
    )
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    terminados: list[Trabajo] = []
    trabajo = Trabajo(
        id="t1",
        carpeta=carpeta,
        funcion=partial(exec, codigo),
        argumentos=(),
        creado=time.monotonic(),
    )

    async def escenario() -> None:
        cola = ColaEnMemoria(
            simultaneos=1, capacidad=1, tiempo_maximo_s=2, al_terminar=terminados.append
        )
        await cola.iniciar()
        try:
            cola.encolar(trabajo)
            while trabajo.estado != "error":
                await asyncio.sleep(0.05)
        finally:
            await cola.detener()

    asyncio.run(escenario())
    assert trabajo.codigo == "tiempo-agotado"
    time.sleep(5)
    assert not marca.exists()


# --- Registros ------------------------------------------------------------------------------


def test_los_rechazos_no_registran_lo_que_manda_el_cliente(
    base: Path,
    pdf: bytes,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    datos = pdf.replace(b"\n", b"\n%" + CONTENIDO + b"\n", 1)
    with caplog.at_level(logging.DEBUG), _cliente(base, capacidad_cola=1) as cliente:
        peticiones = [
            ({"herramienta": SECRETO}, PDF, datos),
            ({"herramienta": "ejemplo-servidor"}, {"Content-Type": SECRETO.encode()}, datos),
            (
                {"herramienta": "ejemplo-servidor"},
                {**PDF, "X-Navaja-Opciones": SECRETO.encode()},
                datos,
            ),
            (
                {"herramienta": "ejemplo-servidor"},
                {**PDF, "X-Navaja-Opciones": f'{{"k":"{SECRETO}"}}'.encode()},
                datos,
            ),
            ({"herramienta": "ejemplo-servidor"}, PDF, datos + b"x" * LIMITE),
        ]
        for consulta, cabeceras, cuerpo in peticiones:
            respuesta = cliente.post(
                "/api/trabajos", params=consulta, content=cuerpo, headers=cabeceras
            )
            if respuesta.status_code == 202:
                _esperar_fin(cliente, respuesta.json()["id"])
        cliente.get(f"/api/trabajos/{SECRETO}")
        _subir_asgi(cliente, (_trozo(datos), DESCONEXION))
    salida, errores = capfd.readouterr()
    for texto in (_registros(caplog), salida, errores):
        assert SECRETO not in texto
        assert CONTENIDO.decode() not in texto
        assert str(base) not in texto


def test_el_proceso_del_trabajo_no_escribe_nada_al_fallar(
    base: Path, pdf: bytes, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una excepción con el contenido dentro no llega a la salida de errores."""
    with _cliente(base) as cliente:
        _hacer_lentos(cliente, monkeypatch, f"raise ValueError({CONTENIDO.decode()!r})")
        id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
        estado = _esperar_fin(cliente, id_trabajo)
        assert estado["codigo"] == "desconocido"
    salida, errores = capfd.readouterr()
    assert CONTENIDO.decode() not in salida + errores
    assert "Traceback" not in salida + errores


def test_un_id_nuevo_no_aparece_en_ningun_registro(
    base: Path, pdf: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG), _cliente(base, tiempo_maximo_s=1.5) as cliente:
        id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
        _esperar_fin(cliente, id_trabajo)
        cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
        cliente.get(f"/api/trabajos/{nuevo_id()}")
    assert id_trabajo not in _registros(caplog)
