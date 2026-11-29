"""La cola no admite un trabajo que caducaría antes de terminar.

La caducidad cuenta desde la subida y un trabajo espera a los que tiene delante: si lo que
queda por procesar, repartido entre los simultáneos, más su tiempo máximo y el margen para
descargar pasa de la caducidad, la subida se rechaza con `cola-llena`. La cola no se inicia: los
trabajos se quedan en cola y la prueba controla el reloj.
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
    # 600 + 120 + 60 = 780: cabe; con otro más, 900.
    gestor.reservar(LIMITE)
    with pytest.raises(ColaLlena):
        gestor.reservar(LIMITE)


def test_las_subidas_en_curso_cuentan_y_al_liberarse_dejan_su_tiempo(tmp_path: Path) -> None:
    gestor = _gestor(tmp_path, _Reloj())
    reservas = [gestor.reservar(LIMITE, 240)[0] for _ in range(3)]
    with pytest.raises(ColaLlena):
        gestor.reservar(LIMITE, 240)
    gestor.liberar(reservas[0])
    assert gestor.segundos_pendientes() == 480
    gestor.reservar(LIMITE, 240)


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
