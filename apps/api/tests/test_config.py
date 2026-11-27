"""Configuración de los trabajos leída de variables de entorno."""

import tempfile
from pathlib import Path

import pytest

from navaja_api.config import MIB, Config, leer_config


def test_valores_por_defecto_de_la_arquitectura() -> None:
    config = leer_config({})
    assert config.tamano_maximo_bytes == 50 * MIB
    assert config.capacidad_cola == 10
    assert config.simultaneos == 1
    assert config.tiempo_maximo_s == 120
    assert config.tiempo_subida_s == 120
    assert config.presupuesto_bytes == 448 * MIB
    assert config.memoria_trabajo_bytes == 768 * MIB
    # 14,5 minutos más los 30 s de la limpieza: como mucho 15 minutos.
    assert config.caducidad_s == 870
    assert config.caducidad_s + config.intervalo_limpieza_s == 900
    assert config.carpeta_trabajos == Path(tempfile.gettempdir()) / "navaja-trabajos"


def test_lee_las_variables(tmp_path: Path) -> None:
    config = leer_config(
        {
            "NAVAJA_CARPETA_TRABAJOS": str(tmp_path),
            "NAVAJA_TAMANO_MAXIMO_MB": "20",
            "NAVAJA_CAPACIDAD_COLA": "3",
            "NAVAJA_TRABAJOS_SIMULTANEOS": "2",
            "NAVAJA_TIEMPO_MAXIMO_S": "300",
            "NAVAJA_TIEMPO_SUBIDA_S": "60",
            "NAVAJA_PRESUPUESTO_TRABAJOS_MB": "200",
            "NAVAJA_MEMORIA_TRABAJO_MB": "512",
            "NAVAJA_CADUCIDAD_S": "300",
        }
    )
    assert config.carpeta_trabajos == tmp_path
    assert config.tamano_maximo_bytes == 20 * MIB
    assert config.capacidad_cola == 3
    assert config.simultaneos == 2
    assert config.tiempo_maximo_s == 300
    assert config.tiempo_subida_s == 60
    assert config.presupuesto_bytes == 200 * MIB
    assert config.memoria_trabajo_bytes == 512 * MIB
    assert config.caducidad_s == 300


def test_una_variable_vacia_usa_el_valor_por_defecto() -> None:
    assert leer_config({"NAVAJA_CAPACIDAD_COLA": "  "}).capacidad_cola == 10


@pytest.mark.parametrize(
    ("variable", "valor"),
    [
        ("NAVAJA_TRABAJOS_SIMULTANEOS", "3"),
        ("NAVAJA_TRABAJOS_SIMULTANEOS", "0"),
        ("NAVAJA_CAPACIDAD_COLA", "0"),
        ("NAVAJA_TAMANO_MAXIMO_MB", "0"),
        ("NAVAJA_TIEMPO_MAXIMO_S", "-1"),
        # La interfaz promete el borrado como mucho a los 15 minutos, contando la limpieza.
        ("NAVAJA_CADUCIDAD_S", "871"),
        ("NAVAJA_CADUCIDAD_S", "900"),
        ("NAVAJA_CADUCIDAD_S", "0"),
        ("NAVAJA_TIEMPO_SUBIDA_S", "0"),
        ("NAVAJA_MEMORIA_TRABAJO_MB", "0"),
        # El presupuesto debe admitir al menos una subida de 50 MiB.
        ("NAVAJA_PRESUPUESTO_TRABAJOS_MB", "49"),
        ("NAVAJA_CARPETA_TRABAJOS", "relativa/trabajos"),
    ],
)
def test_valores_fuera_de_rango_paran_el_arranque(variable: str, valor: str) -> None:
    with pytest.raises(ValueError):
        leer_config({variable: valor})


def test_un_numero_mal_escrito_nombra_la_variable_sin_el_valor() -> None:
    with pytest.raises(ValueError) as error:
        leer_config({"NAVAJA_CAPACIDAD_COLA": "diez-secreto"})
    assert "NAVAJA_CAPACIDAD_COLA" in str(error.value)
    assert "diez-secreto" not in str(error.value)
    assert error.value.__cause__ is None


def test_la_config_es_inmutable(tmp_path: Path) -> None:
    config = Config(carpeta_trabajos=tmp_path)
    with pytest.raises(AttributeError):
        config.simultaneos = 2  # type: ignore[misc]


@pytest.mark.parametrize(("caducidad", "intervalo"), [(880, 20), (899, 1), (1, 1)])
def test_caducidad_e_intervalo_que_suman_hasta_15_minutos(
    tmp_path: Path, caducidad: float, intervalo: float
) -> None:
    Config(carpeta_trabajos=tmp_path, caducidad_s=caducidad, intervalo_limpieza_s=intervalo)


@pytest.mark.parametrize(("caducidad", "intervalo"), [(880, 21), (900, 0.5), (870, 0), (870, -1)])
def test_caducidad_e_intervalo_que_pasan_de_15_minutos(
    tmp_path: Path, caducidad: float, intervalo: float
) -> None:
    with pytest.raises(ValueError):
        Config(carpeta_trabajos=tmp_path, caducidad_s=caducidad, intervalo_limpieza_s=intervalo)
