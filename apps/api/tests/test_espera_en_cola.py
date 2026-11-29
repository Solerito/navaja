"""La cola no admite un trabajo que caducaría antes de terminar.

La caducidad cuenta desde la subida y un trabajo espera a los que tiene delante en la cola: si
lo que queda por procesar, repartido entre los simultáneos, más su tiempo máximo, lo que lleva
desde la subida y el margen para descargar pasa de la caducidad, se rechaza con `cola-llena`, al
empezar la subida o al terminarla. Las otras subidas en curso no cuentan. La cola no se inicia:
los trabajos se quedan en cola y la prueba controla el reloj.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from navaja_api.config import Config
from navaja_api.herramientas.ejemplo_servidor import ejemplo_servidor
from navaja_api.herramientas.pdf_a_markdown import pdf_a_markdown
from navaja_api.main import crear_app
from navaja_api.trabajos.cola import ColaLlena
from navaja_api.trabajos.gestor import MARGEN_DESCARGA_S, GestorTrabajos

LIMITE = 1000


class _Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


def _gestor(tmp_path: Path, reloj: _Reloj, *, simultaneos: int = 1) -> GestorTrabajos:
    gestor = GestorTrabajos(
        Config(
            carpeta_trabajos=tmp_path / "trabajos",
            caducidad_s=870,
            tiempo_maximo_s=120,
            simultaneos=simultaneos,
            capacidad_cola=10,
            tamano_maximo_bytes=LIMITE,
            presupuesto_bytes=100 * LIMITE,
        ),
        reloj=reloj,
    )
    gestor.preparar_carpeta()
    return gestor


def _encolar(gestor: GestorTrabajos, tiempo: float | None) -> str:
    herramienta = pdf_a_markdown if tiempo == 240 else ejemplo_servidor
    id_trabajo, entrada = gestor.reservar(LIMITE, tiempo)
    entrada.write_bytes(b"%PDF-1.4\n")
    gestor.encolar(id_trabajo, herramienta, 9, {})
    return id_trabajo


def test_con_trabajos_de_240_s_solo_caben_los_que_terminan_antes_de_caducar(
    tmp_path: Path,
) -> None:
    """870 s de caducidad y 60 de margen: delante de uno de 240 s caben como mucho 570 s, es
    decir, dos trabajos de 240 s (el tercero espera 480 s y acaba a los 780)."""
    gestor = _gestor(tmp_path, _Reloj())
    for _ in range(3):
        _encolar(gestor, 240)
    assert gestor.segundos_pendientes() == 720
    with pytest.raises(ColaLlena):
        gestor.reservar(LIMITE, 240)
    # Uno corto sí cabe: 720 + 60 + 60 ≤ 870.
    gestor.reservar(LIMITE, 60)


def test_sin_tiempo_en_la_ficha_cuenta_el_del_servidor(tmp_path: Path) -> None:
    gestor = _gestor(tmp_path, _Reloj())
    for _ in range(5):
        _encolar(gestor, None)
    assert gestor.segundos_pendientes() == 5 * 120
    # 600 + 120 + 60 = 780: cabe; con otro más en la cola, 900.
    gestor.reservar(LIMITE)
    _encolar(gestor, None)
    with pytest.raises(ColaLlena):
        gestor.reservar(LIMITE)


def test_unas_subidas_lentas_no_bloquean_a_las_demas(tmp_path: Path) -> None:
    """Las subidas en curso no cuentan: tres subidas lentas a `pdf-a-markdown` no dejan sin
    sitio a `comprimir`."""
    gestor = _gestor(tmp_path, _Reloj())
    for _ in range(5):
        gestor.reservar(LIMITE, 240)
    assert gestor.segundos_pendientes() == 0
    gestor.reservar(LIMITE)
    gestor.reservar(LIMITE, 240)


def test_al_terminar_la_subida_se_vuelve_a_mirar_con_lo_que_tenga_delante(
    tmp_path: Path,
) -> None:
    """Las reservas entran en la cola al terminar su subida: la cuarta de 240 s ya no cabe y
    su reserva se puede liberar entera."""
    gestor = _gestor(tmp_path, _Reloj())
    reservas = [gestor.reservar(LIMITE, 240) for _ in range(4)]
    for id_trabajo, entrada in reservas[:3]:
        entrada.write_bytes(b"%PDF-1.4\n")
        gestor.encolar(id_trabajo, pdf_a_markdown, 9, {})
    id_cuarto, entrada_cuarto = reservas[3]
    entrada_cuarto.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ColaLlena):
        gestor.encolar(id_cuarto, pdf_a_markdown, 9, {})
    # Como hace la ruta con `ColaLlena`: se libera todo.
    gestor.liberar(id_cuarto)
    assert not entrada_cuarto.parent.exists()
    assert gestor.bytes_apartados == 3 * 9
    assert gestor.segundos_pendientes() == 720


def test_al_terminar_la_subida_cuenta_lo_que_ha_tardado(tmp_path: Path) -> None:
    """Con la cola vacía, una subida que ha tardado 600 s ya no tiene tiempo: 600 + 240 + 60
    pasa de 870."""
    reloj = _Reloj()
    gestor = _gestor(tmp_path, reloj)
    id_trabajo, entrada = gestor.reservar(LIMITE, 240)
    entrada.write_bytes(b"%PDF-1.4\n")
    reloj.ahora += 600
    with pytest.raises(ColaLlena):
        gestor.encolar(id_trabajo, pdf_a_markdown, 9, {})
    # Con 500 s sí: 500 + 240 + 60 = 800.
    otro, entrada_otro = gestor.reservar(LIMITE, 240)
    entrada_otro.write_bytes(b"%PDF-1.4\n")
    reloj.ahora += 500
    gestor.encolar(otro, pdf_a_markdown, 9, {})


def test_la_espera_se_reparte_entre_los_simultaneos(tmp_path: Path) -> None:
    gestor = _gestor(tmp_path, _Reloj(), simultaneos=2)
    ids = [_encolar(gestor, 240) for _ in range(5)]
    # 1200 / 2 + 240 + 60 = 900 > 870.
    with pytest.raises(ColaLlena):
        gestor.reservar(LIMITE, 240)
    # Con cuatro delante, 960 / 2 + 240 + 60 = 780.
    gestor.borrar(ids[0])
    assert not gestor.caduca_antes_de_terminar(240)
    assert gestor.caduca_antes_de_terminar(870 - 480 - MARGEN_DESCARGA_S + 1)
    gestor.reservar(LIMITE, 240)


def test_de_uno_que_se_procesa_solo_cuenta_lo_que_le_queda(tmp_path: Path) -> None:
    reloj = _Reloj()
    gestor = _gestor(tmp_path, reloj)
    ids = [_encolar(gestor, 240) for _ in range(3)]
    trabajo = gestor.obtener(ids[0])
    assert trabajo is not None
    trabajo.estado = "procesando"
    trabajo.iniciado = reloj.ahora
    reloj.ahora += 200
    assert gestor.segundos_pendientes() == 40 + 480
    gestor.reservar(LIMITE, 240)


def test_los_terminados_y_cancelados_no_cuentan(tmp_path: Path) -> None:
    gestor = _gestor(tmp_path, _Reloj())
    ids = [_encolar(gestor, 240) for _ in range(3)]
    terminado = gestor.obtener(ids[0])
    cancelado = gestor.obtener(ids[1])
    assert terminado is not None and cancelado is not None
    terminado.estado = "terminado"
    cancelado.cancelado = True
    assert gestor.segundos_pendientes() == 240


def test_por_la_api_un_trabajo_que_caducaria_en_cola_da_cola_llena(
    tmp_path: Path, pdf_de_prueba: object
) -> None:
    datos = pdf_de_prueba().read_bytes()  # type: ignore[attr-defined]
    config = Config(carpeta_trabajos=tmp_path / "base", caducidad_s=600, tiempo_maximo_s=120)
    with TestClient(crear_app(config)) as cliente:
        gestor: GestorTrabajos = cliente.app.state.trabajos  # type: ignore[attr-defined]
        # Para la cola: los trabajos se quedan esperando.
        cliente.portal.call(gestor._cola.detener)  # type: ignore[union-attr]
        url = "/api/trabajos?herramienta=pdf-a-markdown"
        cabeceras = {"Content-Type": "application/pdf"}
        # 600 de caducidad: con uno de 240 delante, 240 + 240 + 60 = 540 cabe; con dos, no.
        for _ in range(2):
            assert cliente.post(url, content=datos, headers=cabeceras).status_code == 202
        respuesta = cliente.post(url, content=datos, headers=cabeceras)
        assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
        # Uno de 120 s (`ejemplo-servidor`, sin tiempo en la ficha): 480 + 120 + 60 > 600.
        otro = cliente.post(
            "/api/trabajos?herramienta=ejemplo-servidor", content=datos, headers=cabeceras
        )
        assert otro.status_code == 503


def test_por_la_api_si_al_terminar_la_subida_ya_no_cabe_da_cola_llena_y_no_deja_nada(
    tmp_path: Path, pdf_de_prueba: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    datos = pdf_de_prueba().read_bytes()  # type: ignore[attr-defined]
    base = tmp_path / "base"
    llamadas: list[float] = []

    def cabe_solo_al_empezar(
        _gestor: GestorTrabajos, _tiempo: float, transcurrido_s: float = 0
    ) -> bool:
        llamadas.append(transcurrido_s)
        return len(llamadas) > 1

    monkeypatch.setattr(GestorTrabajos, "caduca_antes_de_terminar", cabe_solo_al_empezar)
    with TestClient(crear_app(Config(carpeta_trabajos=base))) as cliente:
        respuesta = cliente.post(
            "/api/trabajos?herramienta=pdf-a-markdown",
            content=datos,
            headers={"Content-Type": "application/pdf"},
        )
        gestor: GestorTrabajos = cliente.app.state.trabajos  # type: ignore[attr-defined]
        assert (respuesta.status_code, respuesta.json()) == (503, {"codigo": "cola-llena"})
        assert len(llamadas) == 2
        assert gestor.bytes_apartados == 0
        assert [p for p in base.iterdir() if p.is_dir()] == []
