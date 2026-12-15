"""Rutas `/api/trabajos` con la herramienta de ejemplo del servidor."""

import asyncio
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.main import crear_app
from navaja_api.trabajos.cola import ColaLlena
from navaja_api.trabajos.gestor import GestorTrabajos, ReservaCaducada
from navaja_api.trabajos.limpieza import es_id, nuevo_id

CrearPdf = Callable[..., Path]

LIMITE = 64 * 1024
PDF = {"Content-Type": "application/pdf"}
URL = "/api/trabajos?herramienta=ejemplo-servidor"


@pytest.fixture
def base(tmp_path: Path) -> Path:
    return tmp_path / "trabajos"


@pytest.fixture
def cliente(base: Path) -> Iterator[TestClient]:
    config = Config(carpeta_trabajos=base, tamano_maximo_bytes=LIMITE, capacidad_cola=3)
    with TestClient(crear_app(config)) as cliente:
        yield cliente


@pytest.fixture
def pdf(pdf_de_prueba: CrearPdf) -> bytes:
    return pdf_de_prueba(tamano=4096).read_bytes()


def _gestor(cliente: TestClient) -> GestorTrabajos:
    return cliente.app.state.trabajos  # type: ignore[attr-defined]


def _parar_cola(cliente: TestClient) -> None:
    """Para los trabajadores: los trabajos nuevos se quedan en cola."""
    cliente.portal.call(_gestor(cliente)._cola.detener)  # type: ignore[union-attr]


def _esperar_fin(cliente: TestClient, id_trabajo: str) -> dict[str, object]:
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()
        if estado["estado"] in ("terminado", "error"):
            return estado
        time.sleep(0.05)
    raise AssertionError("El trabajo no terminó a tiempo")


def _carpetas(base: Path) -> list[Path]:
    return [entrada for entrada in base.iterdir() if es_id(entrada.name)]


def test_crear_consultar_y_descargar(cliente: TestClient, base: Path, pdf: bytes) -> None:
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert respuesta.status_code == 202
    cuerpo = respuesta.json()
    assert es_id(cuerpo["id"])
    assert cuerpo["estado"] in ("en-cola", "procesando")
    assert cuerpo["donde"] == "servidor"
    assert respuesta.headers["cache-control"] == "no-store"

    estado = _esperar_fin(cliente, cuerpo["id"])
    assert estado == {
        "estado": "terminado",
        "donde": "servidor",
        "progreso": None,
        "codigo": None,
        "aviso": None,
    }

    descarga = cliente.get(f"/api/trabajos/{cuerpo['id']}/resultado")
    assert descarga.status_code == 200
    assert descarga.content == pdf
    assert descarga.headers["content-type"] == "application/pdf"
    assert descarga.headers["content-disposition"] == 'attachment; filename="copia.pdf"'
    assert descarga.headers["x-content-type-options"] == "nosniff"
    assert descarga.headers["cache-control"] == "no-store"

    # Al descargar se borra: ni carpeta, ni estado, ni segunda descarga.
    assert _carpetas(base) == []
    assert cliente.get(f"/api/trabajos/{cuerpo['id']}").status_code == 404
    segunda = cliente.get(f"/api/trabajos/{cuerpo['id']}/resultado")
    assert (segunda.status_code, segunda.json()) == (404, {"codigo": "trabajo-no-encontrado"})


def test_la_entrada_se_guarda_con_un_nombre_del_servidor(
    cliente: TestClient, base: Path, pdf: bytes
) -> None:
    _parar_cola(cliente)
    respuesta = cliente.post(
        URL,
        content=pdf,
        headers={**PDF, "Content-Disposition": 'attachment; filename="mi-informe.pdf"'},
    )
    carpeta = base / respuesta.json()["id"]
    assert [ruta.name for ruta in carpeta.iterdir()] == ["entrada.pdf"]


def test_413_si_el_tamano_declarado_pasa_del_limite(cliente: TestClient, base: Path) -> None:
    respuesta = cliente.post(URL, content=b"%PDF-" + b"x" * LIMITE, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (413, {"codigo": "demasiado-grande"})
    assert _carpetas(base) == []


def test_413_durante_la_subida_sin_tamano_declarado(cliente: TestClient, base: Path) -> None:
    def trozos() -> Iterator[bytes]:
        yield b"%PDF-1.4\n"
        for _ in range(LIMITE // 1024 + 1):
            yield b"x" * 1024

    respuesta = cliente.post(URL, content=trozos(), headers=PDF)
    assert "content-length" not in respuesta.request.headers
    assert (respuesta.status_code, respuesta.json()) == (413, {"codigo": "demasiado-grande"})
    assert _carpetas(base) == []


def test_justo_en_el_limite_se_admite(cliente: TestClient, pdf_de_prueba: CrearPdf) -> None:
    pdf = pdf_de_prueba(tamano=LIMITE).read_bytes()
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert respuesta.status_code == 202
    assert _esperar_fin(cliente, respuesta.json()["id"])["estado"] == "terminado"


@pytest.mark.parametrize("id_trabajo", [nuevo_id(), "no-existe", "a" * 200])
def test_id_desconocido_404(cliente: TestClient, id_trabajo: str) -> None:
    for ruta in (f"/api/trabajos/{id_trabajo}", f"/api/trabajos/{id_trabajo}/resultado"):
        respuesta = cliente.get(ruta)
        assert (respuesta.status_code, respuesta.json()) == (
            404,
            {"codigo": "trabajo-no-encontrado"},
        )


@pytest.mark.parametrize("id_trabajo", [nuevo_id(), "no-existe", "a" * 200])
def test_cancelar_un_id_desconocido_404(cliente: TestClient, id_trabajo: str) -> None:
    respuesta = cliente.delete(f"/api/trabajos/{id_trabajo}")
    assert (respuesta.status_code, respuesta.json()) == (404, {"codigo": "trabajo-no-encontrado"})


def test_cancelar_un_trabajo_en_cola_lo_saca_y_borra_su_carpeta(
    cliente: TestClient, base: Path, pdf: bytes
) -> None:
    _parar_cola(cliente)
    id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
    assert _carpetas(base) != []

    respuesta = cliente.delete(f"/api/trabajos/{id_trabajo}")
    assert respuesta.status_code == 204
    assert respuesta.headers["cache-control"] == "no-store"
    assert _carpetas(base) == []
    # Su hueco sigue apartado hasta que un trabajador lo saque de la cola (ver `test_cola_llena`).
    assert _gestor(cliente)._cola._ocupados == 1  # type: ignore[union-attr]
    assert cliente.get(f"/api/trabajos/{id_trabajo}").status_code == 404
    assert cliente.delete(f"/api/trabajos/{id_trabajo}").status_code == 404


def test_cancelar_un_trabajo_terminado_borra_el_resultado(
    cliente: TestClient, base: Path, pdf: bytes
) -> None:
    id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
    assert _esperar_fin(cliente, id_trabajo)["estado"] == "terminado"

    assert cliente.delete(f"/api/trabajos/{id_trabajo}").status_code == 204
    assert _carpetas(base) == []
    assert cliente.get(f"/api/trabajos/{id_trabajo}/resultado").status_code == 404


def test_un_pdf_falso_acaba_en_error_y_se_borra_en_el_momento(
    cliente: TestClient, base: Path
) -> None:
    respuesta = cliente.post(URL, content=b"MZ\x90\x00 ejecutable", headers=PDF)
    assert respuesta.status_code == 202
    id_trabajo = respuesta.json()["id"]
    estado = _esperar_fin(cliente, id_trabajo)
    assert (estado["estado"], estado["codigo"]) == ("error", "no-es-pdf")
    assert not (base / id_trabajo).exists()
    descarga = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert (descarga.status_code, descarga.json()) == (409, {"codigo": "trabajo-no-terminado"})


def test_opciones_que_la_herramienta_no_admite_acaban_en_error(
    cliente: TestClient, base: Path, pdf: bytes
) -> None:
    respuesta = cliente.post(
        URL, content=pdf, headers={**PDF, "X-Navaja-Opciones": '{"nivel":"alto"}'}
    )
    assert respuesta.status_code == 202
    estado = _esperar_fin(cliente, respuesta.json()["id"])
    assert (estado["estado"], estado["codigo"]) == ("error", "opciones-no-validas")
    assert _carpetas(base) == []


@pytest.mark.parametrize(
    "opciones", ["no-es-json", "[1,2]", '"texto"', "{" * 3000, "[" * 1000 + "]" * 1000]
)
def test_opciones_que_no_son_un_objeto_json_400(
    cliente: TestClient, base: Path, pdf: bytes, opciones: str
) -> None:
    respuesta = cliente.post(
        "/api/trabajos",
        params={"herramienta": "ejemplo-servidor"},
        content=pdf,
        headers={**PDF, "X-Navaja-Opciones": opciones},
    )
    assert (respuesta.status_code, respuesta.json()) == (400, {"codigo": "opciones-no-validas"})
    assert _carpetas(base) == []


@pytest.mark.parametrize("herramienta", ["no-existe", "", "ejemplo-navegador"])
def test_herramienta_desconocida_404(cliente: TestClient, pdf: bytes, herramienta: str) -> None:
    respuesta = cliente.post(
        "/api/trabajos", params={"herramienta": herramienta}, content=pdf, headers=PDF
    )
    assert (respuesta.status_code, respuesta.json()) == (
        404,
        {"codigo": "herramienta-no-encontrada"},
    )


@pytest.mark.parametrize(
    "tipo", [None, "multipart/form-data; boundary=x", "text/plain", "application/octet-stream"]
)
def test_solo_admite_application_pdf(
    cliente: TestClient, base: Path, pdf: bytes, tipo: str | None
) -> None:
    cabeceras = {} if tipo is None else {"Content-Type": tipo}
    respuesta = cliente.post(URL, content=pdf, headers=cabeceras)
    assert (respuesta.status_code, respuesta.json()) == (415, {"codigo": "tipo-no-admitido"})
    assert _carpetas(base) == []


def test_cuerpo_vacio_400(cliente: TestClient, base: Path) -> None:
    respuesta = cliente.post(URL, content=b"", headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (400, {"codigo": "sin-archivos"})
    assert _carpetas(base) == []


def test_descargar_antes_de_terminar_409(cliente: TestClient, pdf: bytes) -> None:
    _parar_cola(cliente)
    id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
    assert cliente.get(f"/api/trabajos/{id_trabajo}").json()["estado"] == "en-cola"
    respuesta = cliente.get(f"/api/trabajos/{id_trabajo}/resultado")
    assert (respuesta.status_code, respuesta.json()) == (409, {"codigo": "trabajo-no-terminado"})


def test_cola_llena_503(cliente: TestClient, base: Path, pdf: bytes) -> None:
    _parar_cola(cliente)
    for _ in range(3):
        assert cliente.post(URL, content=pdf, headers=PDF).status_code == 202
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
    assert len(_carpetas(base)) == 3


def test_si_la_cola_se_llena_durante_la_subida_se_libera_la_carpeta(
    cliente: TestClient, base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def llena(*_: object) -> None:
        raise ColaLlena

    monkeypatch.setattr(_gestor(cliente)._cola, "encolar", llena)
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
    assert _carpetas(base) == []


def test_sin_sitio_en_disco_503_sin_rutas(
    cliente: TestClient, base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def sin_sitio(*_: object) -> int:
        raise OSError(28, "No space left on device", str(base / "secreto"))

    monkeypatch.setattr("navaja_api.trabajos.rutas.guardar_subida", sin_sitio)
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
    assert "secreto" not in respuesta.text
    assert _carpetas(base) == []


def test_al_arrancar_se_borran_los_trabajos_anteriores(base: Path) -> None:
    # Propia y con permisos 0700, o el servidor no arranca.
    base.mkdir(mode=0o700)
    base.chmod(0o700)
    viejo = base / nuevo_id()
    viejo.mkdir()
    (viejo / "entrada.pdf").write_bytes(b"%PDF-1.4\n")
    with TestClient(crear_app(Config(carpeta_trabajos=base))):
        assert not viejo.exists()


def test_al_apagar_se_borran_los_trabajos(base: Path, pdf: bytes) -> None:
    with TestClient(crear_app(Config(carpeta_trabajos=base))) as cliente:
        _parar_cola(cliente)
        assert cliente.post(URL, content=pdf, headers=PDF).status_code == 202
        assert len(_carpetas(base)) == 1
    assert _carpetas(base) == []


def test_solo_post_para_crear(cliente: TestClient) -> None:
    assert cliente.get("/api/trabajos").status_code == 405


def test_las_opciones_en_la_consulta_no_se_leen(cliente: TestClient, pdf: bytes) -> None:
    respuesta = cliente.post(URL + '&opciones={"nivel":"alto"}', content=pdf, headers=PDF)
    assert _esperar_fin(cliente, respuesta.json()["id"])["estado"] == "terminado"


def test_sin_la_variable_la_herramienta_de_ejemplo_no_esta_publicada(
    base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NAVAJA_HERRAMIENTA_EJEMPLO")
    with TestClient(crear_app(Config(carpeta_trabajos=base))) as cliente:
        respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (
        404,
        {"codigo": "herramienta-no-encontrada"},
    )


@pytest.mark.parametrize(
    ("metodo", "ruta", "estado", "codigo"),
    [
        ("GET", "/api/no-existe", 404, "ruta-no-encontrada"),
        ("GET", "/api/trabajos/a/b/c", 404, "ruta-no-encontrada"),
        ("GET", "/api/trabajos", 405, "metodo-no-admitido"),
        ("PUT", f"/api/trabajos/{nuevo_id()}", 405, "metodo-no-admitido"),
        ("POST", "/api/salud", 405, "metodo-no-admitido"),
    ],
)
def test_404_y_405_con_codigo(
    cliente: TestClient, metodo: str, ruta: str, estado: int, codigo: str
) -> None:
    respuesta = cliente.request(metodo, ruta)
    assert (respuesta.status_code, respuesta.json()) == (estado, {"codigo": codigo})
    assert respuesta.headers["cache-control"] == "no-store"
    if estado == 405:
        assert respuesta.headers["allow"]


def test_una_subida_lenta_408_y_libera_la_reserva(
    base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def lenta(*_: object) -> int:
        await asyncio.sleep(30)
        return 0

    monkeypatch.setattr("navaja_api.trabajos.rutas.guardar_subida", lenta)
    config = Config(carpeta_trabajos=base, tiempo_subida_s=0.3)
    with TestClient(crear_app(config)) as cliente:
        respuesta = cliente.post(URL, content=pdf, headers=PDF)
        assert (respuesta.status_code, respuesta.json()) == (408, {"codigo": "subida-lenta"})
        assert _gestor(cliente).bytes_apartados == 0
        assert _gestor(cliente).hay_sitio()
    assert _carpetas(base) == []


def test_si_la_reserva_caduco_durante_la_subida_408(
    cliente: TestClient, base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def caducada(*_: object) -> None:
        raise ReservaCaducada

    monkeypatch.setattr(_gestor(cliente), "encolar", caducada)
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (408, {"codigo": "subida-lenta"})
    assert _carpetas(base) == []


def test_sin_presupuesto_503(base: Path, pdf: bytes) -> None:
    # El presupuesto admite una subida de LIMITE; tras la primera (4 KiB) no cabe otra.
    config = Config(carpeta_trabajos=base, tamano_maximo_bytes=LIMITE, presupuesto_bytes=LIMITE)
    with TestClient(crear_app(config)) as cliente:
        _parar_cola(cliente)
        assert cliente.post(URL, content=pdf, headers=PDF).status_code == 202
        respuesta = cliente.post(URL, content=pdf, headers=PDF)
        assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
        assert len(_carpetas(base)) == 1


def test_si_no_se_puede_crear_la_carpeta_503(
    cliente: TestClient, base: Path, pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_sitio(*_: object) -> None:
        raise OSError(28, "No space left on device", str(base / "secreto"))

    monkeypatch.setattr(_gestor(cliente), "reservar", sin_sitio)
    respuesta = cliente.post(URL, content=pdf, headers=PDF)
    assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
    assert "secreto" not in respuesta.text


def test_la_descarga_no_anuncia_rangos(cliente: TestClient, pdf: bytes) -> None:
    id_trabajo = cliente.post(URL, content=pdf, headers=PDF).json()["id"]
    _esperar_fin(cliente, id_trabajo)
    descarga = cliente.get(
        f"/api/trabajos/{id_trabajo}/resultado",
        headers={"Range": "bytes=0-9", "If-Range": "x"},
    )
    assert descarga.status_code == 200
    assert "accept-ranges" not in descarga.headers
    assert descarga.content == pdf
