"""Limpieza de los trabajos: al arrancar, al fallar, al caducar y carpetas huérfanas.

La cola no se inicia: los trabajos se quedan en cola y la prueba controla el reloj.
"""

import asyncio
import os
import stat
from pathlib import Path

import pytest

from navaja_api.config import Config
from navaja_api.herramientas.contrato import Resultado
from navaja_api.herramientas.ejemplo_servidor import ejemplo_servidor
from navaja_api.trabajos.cola import ColaLlena
from navaja_api.trabajos.gestor import NOMBRE_ENTRADA, GestorTrabajos, ReservaCaducada
from navaja_api.trabajos.limpieza import (
    CarpetaInsegura,
    comprobar_carpeta_trabajos,
    es_id,
    nuevo_id,
)

LIMITE = 1000
PRESUPUESTO = 2500


class _Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


@pytest.fixture
def reloj() -> _Reloj:
    return _Reloj()


@pytest.fixture
def gestor(tmp_path: Path, reloj: _Reloj) -> GestorTrabajos:
    gestor = GestorTrabajos(
        Config(
            carpeta_trabajos=tmp_path / "trabajos",
            caducidad_s=870,
            tamano_maximo_bytes=LIMITE,
            presupuesto_bytes=PRESUPUESTO,
            capacidad_cola=3,
        ),
        reloj=reloj,
    )
    gestor.preparar_carpeta()
    return gestor


def _encolado(gestor: GestorTrabajos) -> str:
    id_trabajo, entrada = gestor.reservar(LIMITE)
    entrada.write_bytes(b"%PDF-1.4\n")
    gestor.encolar(id_trabajo, ejemplo_servidor, 9, {})
    return id_trabajo


def test_los_ids_son_largos_y_distintos() -> None:
    ids = {nuevo_id() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(es_id(i) for i in ids)


@pytest.mark.parametrize("nombre", ["", "corto", "../" + "a" * 40, "a" * 42 + "/", "a" * 44])
def test_lo_que_no_tiene_forma_de_id_no_es_un_id(nombre: str) -> None:
    assert not es_id(nombre)


def test_al_arrancar_borra_los_trabajos_de_antes_y_nada_mas(tmp_path: Path) -> None:
    base = _carpeta_cerrada(tmp_path / "trabajos")
    viejo = base / nuevo_id()
    viejo.mkdir()
    (viejo / NOMBRE_ENTRADA).write_bytes(b"%PDF-1.4\n")
    suelto = base / nuevo_id()
    suelto.write_bytes(b"x")
    ajeno = base / "no-es-de-navaja"
    ajeno.mkdir()

    GestorTrabajos(Config(carpeta_trabajos=base)).preparar_carpeta()

    assert not viejo.exists()
    assert not suelto.exists()
    # Si la variable apuntara a otra carpeta por error, solo se borra lo que tiene forma de id.
    assert ajeno.exists()


def test_al_arrancar_crea_la_carpeta_si_falta(tmp_path: Path) -> None:
    base = tmp_path / "no" / "existe"
    GestorTrabajos(Config(carpeta_trabajos=base)).preparar_carpeta()
    assert base.is_dir()
    if os.name == "posix":
        assert stat.S_IMODE(base.stat().st_mode) == 0o700


def _carpeta_cerrada(base: Path) -> Path:
    base.mkdir(parents=True)
    base.chmod(0o700)
    return base


@pytest.mark.skipif(os.name == "posix", reason="Solo fuera de POSIX")
def test_en_windows_no_se_comprueban_dueno_ni_permisos(tmp_path: Path) -> None:
    # Los permisos POSIX no existen: una carpeta normal sirve.
    base = tmp_path / "trabajos"
    base.mkdir()
    comprobar_carpeta_trabajos(base)


posix = pytest.mark.skipif(os.name != "posix", reason="Dueño y permisos solo en POSIX")


@posix
def test_no_arranca_si_la_carpeta_no_tiene_permisos_0700(tmp_path: Path) -> None:
    base = tmp_path / "trabajos"
    base.mkdir()
    base.chmod(0o755)
    viejo = base / nuevo_id()
    viejo.mkdir()
    with pytest.raises(CarpetaInsegura, match="0700"):
        GestorTrabajos(Config(carpeta_trabajos=base)).preparar_carpeta()
    # No se ha borrado nada.
    assert viejo.exists()


@posix
def test_no_arranca_si_la_carpeta_es_de_otro_usuario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _carpeta_cerrada(tmp_path / "trabajos")
    dueno = base.stat().st_uid
    monkeypatch.setattr("navaja_api.trabajos.limpieza.os.geteuid", lambda: dueno + 1)
    with pytest.raises(CarpetaInsegura, match="otro usuario"):
        GestorTrabajos(Config(carpeta_trabajos=base)).preparar_carpeta()


@posix
def test_no_arranca_si_la_carpeta_es_un_enlace(tmp_path: Path) -> None:
    destino = _carpeta_cerrada(tmp_path / "ajena")
    viejo = destino / nuevo_id()
    viejo.mkdir()
    base = tmp_path / "trabajos"
    base.symlink_to(destino, target_is_directory=True)
    with pytest.raises(CarpetaInsegura, match="no es una carpeta"):
        GestorTrabajos(Config(carpeta_trabajos=base)).preparar_carpeta()
    # El arranque no ha vaciado la carpeta a la que apunta el enlace.
    assert viejo.exists()


@posix
def test_arranca_con_una_carpeta_propia_y_cerrada(tmp_path: Path) -> None:
    base = _carpeta_cerrada(tmp_path / "trabajos")
    GestorTrabajos(Config(carpeta_trabajos=base)).preparar_carpeta()
    assert base.is_dir()


def test_al_caducar_se_borra_el_trabajo_y_su_carpeta(gestor: GestorTrabajos, reloj: _Reloj) -> None:
    id_trabajo = _encolado(gestor)
    carpeta = gestor.base / id_trabajo
    assert carpeta.is_dir()

    reloj.ahora += 869
    gestor.limpiar_caducados()
    assert gestor.obtener(id_trabajo) is not None
    assert carpeta.is_dir()

    reloj.ahora += 1
    gestor.limpiar_caducados()
    assert gestor.obtener(id_trabajo) is None
    assert not carpeta.exists()
    # El trabajo cancelado deja su sitio en la cola.
    assert gestor.hay_sitio()


def test_la_caducidad_cuenta_desde_la_subida(gestor: GestorTrabajos, reloj: _Reloj) -> None:
    id_trabajo, entrada = gestor.reservar(LIMITE)
    entrada.write_bytes(b"%PDF-1.4\n")
    reloj.ahora += 600
    gestor.encolar(id_trabajo, ejemplo_servidor, 9, {})
    reloj.ahora += 270
    gestor.limpiar_caducados()
    assert gestor.obtener(id_trabajo) is None


def test_una_reserva_abandonada_caduca(gestor: GestorTrabajos, reloj: _Reloj) -> None:
    id_trabajo, _ = gestor.reservar(LIMITE)
    reloj.ahora += 870
    gestor.limpiar_caducados()
    assert not (gestor.base / id_trabajo).exists()


def test_las_carpetas_huerfanas_se_borran(gestor: GestorTrabajos) -> None:
    huerfana = gestor.base / nuevo_id()
    huerfana.mkdir()
    vivo = _encolado(gestor)
    reservado, _ = gestor.reservar(LIMITE)

    gestor.limpiar_caducados()

    assert not huerfana.exists()
    assert (gestor.base / vivo).is_dir()
    assert (gestor.base / reservado).is_dir()


def test_al_fallar_se_borra_la_carpeta_en_el_momento(gestor: GestorTrabajos) -> None:
    id_trabajo = _encolado(gestor)
    trabajo = gestor.obtener(id_trabajo)
    assert trabajo is not None
    trabajo.estado = "error"
    trabajo.codigo = "no-es-pdf"

    gestor._al_terminar(trabajo)

    assert not trabajo.carpeta.exists()
    # El trabajo sigue para que la web lea el código de error.
    assert gestor.obtener(id_trabajo) is trabajo


def test_borrar_quita_el_trabajo_y_la_carpeta(gestor: GestorTrabajos) -> None:
    id_trabajo = _encolado(gestor)
    gestor.borrar(id_trabajo)
    assert gestor.obtener(id_trabajo) is None
    assert not (gestor.base / id_trabajo).exists()
    gestor.borrar(id_trabajo)  # Dos veces no falla.


def test_liberar_deshace_la_reserva(gestor: GestorTrabajos) -> None:
    id_trabajo, entrada = gestor.reservar(LIMITE)
    entrada.write_bytes(b"a medias")
    gestor.liberar(id_trabajo)
    assert not (gestor.base / id_trabajo).exists()


def test_al_apagar_se_vacia_la_carpeta(tmp_path: Path) -> None:
    async def escenario() -> GestorTrabajos:
        gestor = GestorTrabajos(Config(carpeta_trabajos=tmp_path / "trabajos"))
        await gestor.iniciar()
        id_trabajo, entrada = gestor.reservar(1024)
        entrada.write_bytes(b"%PDF-1.4\n")
        gestor.encolar(id_trabajo, ejemplo_servidor, 9, {})
        await gestor.detener()
        return gestor

    gestor = asyncio.run(escenario())
    assert list(gestor.base.iterdir()) == []


# --- Presupuesto de bytes y capacidad --------------------------------------------------------


def _terminar(gestor: GestorTrabajos, id_trabajo: str, *, error: bool = False) -> None:
    """Simula el final del proceso: escribe un resultado de 100 bytes y avisa al gestor."""
    trabajo = gestor.obtener(id_trabajo)
    assert trabajo is not None
    if error:
        trabajo.estado, trabajo.codigo = "error", "no-es-pdf"
    else:
        salida = trabajo.carpeta / "resultado.pdf"
        salida.write_bytes(b"x" * 100)
        trabajo.estado = "terminado"
        trabajo.resultado = Resultado(salida.resolve(), "application/pdf", "copia.pdf")
    gestor._al_terminar(trabajo)


def test_cada_reserva_aparta_el_limite_y_sin_presupuesto_no_hay_sitio(
    gestor: GestorTrabajos,
) -> None:
    gestor.reservar(LIMITE)
    gestor.reservar(LIMITE)
    assert gestor.bytes_apartados == 2 * LIMITE
    # 2000 + 1000 > 2500: aunque la cola admite 3, no cabe en el presupuesto.
    with pytest.raises(ColaLlena):
        gestor.reservar(LIMITE)
    assert len(carpetas := list(gestor.base.iterdir())) == 2, carpetas


def test_al_encolar_se_ajusta_al_tamano_real(gestor: GestorTrabajos) -> None:
    primero = _encolado(gestor)
    assert gestor.bytes_apartados == 9
    segundo, _ = gestor.reservar(LIMITE)
    tercero, _ = gestor.reservar(LIMITE)
    assert gestor.bytes_apartados == 9 + 2 * LIMITE
    gestor.liberar(segundo)
    gestor.liberar(tercero)
    gestor.borrar(primero)
    assert gestor.bytes_apartados == 0


def test_al_terminar_se_borra_la_entrada_y_cuenta_el_resultado(gestor: GestorTrabajos) -> None:
    id_trabajo = _encolado(gestor)
    _terminar(gestor, id_trabajo)
    assert not (gestor.base / id_trabajo / NOMBRE_ENTRADA).exists()
    assert (gestor.base / id_trabajo / "resultado.pdf").is_file()
    assert gestor.bytes_apartados == 100
    gestor.borrar(id_trabajo)
    assert gestor.bytes_apartados == 0


def test_al_fallar_no_aparta_nada(gestor: GestorTrabajos) -> None:
    id_trabajo = _encolado(gestor)
    _terminar(gestor, id_trabajo, error=True)
    assert gestor.bytes_apartados == 0
    assert not (gestor.base / id_trabajo).exists()


def test_las_subidas_en_curso_cuentan_para_la_cola(gestor: GestorTrabajos) -> None:
    gestor.reservar(1)
    _encolado(gestor)
    assert gestor.hay_sitio()
    gestor.reservar(1)
    assert not gestor.hay_sitio()
    with pytest.raises(ColaLlena):
        gestor.reservar(1)


def test_encolar_una_reserva_caducada_falla(gestor: GestorTrabajos, reloj: _Reloj) -> None:
    id_trabajo, entrada = gestor.reservar(LIMITE)
    entrada.write_bytes(b"%PDF-1.4\n")
    reloj.ahora += 870
    gestor.limpiar_caducados()
    with pytest.raises(ReservaCaducada):
        gestor.encolar(id_trabajo, ejemplo_servidor, 9, {})
    assert gestor.obtener(id_trabajo) is None
    assert gestor.bytes_apartados == 0


def test_si_no_se_puede_crear_la_carpeta_se_deshace_la_reserva(
    gestor: GestorTrabajos, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fallar(*_: object, **__: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "mkdir", fallar)
    with pytest.raises(OSError):
        gestor.reservar(LIMITE)
    assert gestor.bytes_apartados == 0
    assert gestor.hay_sitio()
    assert gestor._reservas == {}
