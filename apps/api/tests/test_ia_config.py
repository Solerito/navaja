"""Configuración del proveedor de IA: lectura del entorno, validación y retirada de las claves.

Los valores de los modelos son provisionales (tarea 15, aparcada): aquí solo se fija que se
pueden cambiar con variables de entorno y que lo mal escrito para el arranque sin enseñar la
clave.
"""

from pathlib import Path

import pytest

from navaja_api.config import (
    GEMINI_MODELO_POR_DEFECTO,
    NVIDIA_MODELO_POR_DEFECTO,
    VARIABLES_CLAVES,
    Config,
    ConfigIA,
    Secreto,
    leer_config,
    leer_config_ia,
    retirar_claves_del_entorno,
)

CLAVE = "clave-de-prueba-que-no-debe-salir-5521"


def test_sin_variables_no_hay_claves_ni_modo_preciso() -> None:
    config = leer_config_ia({})
    assert config.principal == "nvidia"
    assert config.reserva == "gemini"
    assert config.nvidia_clave is None
    assert config.gemini_clave is None
    assert not config.con_clave
    assert config.nvidia_modelo == NVIDIA_MODELO_POR_DEFECTO
    assert config.gemini_modelo == GEMINI_MODELO_POR_DEFECTO


def test_los_modelos_se_cambian_con_variables_sin_tocar_el_codigo() -> None:
    config = leer_config_ia(
        {"NAVAJA_NVIDIA_MODELO": "org/otro-modelo", "NAVAJA_GEMINI_MODELO": "gemini-otro"}
    )
    assert config.nvidia_modelo == "org/otro-modelo"
    assert config.gemini_modelo == "gemini-otro"


def test_las_claves_se_leen_dentro_de_un_secreto_que_no_sale_en_texto() -> None:
    config = leer_config_ia({"NAVAJA_NVIDIA_CLAVE": CLAVE, "NAVAJA_GEMINI_CLAVE": f" {CLAVE}2 "})
    assert isinstance(config.nvidia_clave, Secreto)
    assert config.nvidia_clave.revelar() == CLAVE
    assert config.gemini_clave is not None and config.gemini_clave.revelar() == f"{CLAVE}2"
    assert config.con_clave
    for texto in (repr(config), str(config), repr(config.nvidia_clave), str(config.gemini_clave)):
        assert CLAVE not in texto


def test_con_una_sola_clave_ya_hay_modo_preciso() -> None:
    assert leer_config_ia({"NAVAJA_GEMINI_CLAVE": CLAVE}).con_clave


def test_el_proveedor_principal_y_la_reserva() -> None:
    config = leer_config_ia({"NAVAJA_IA_PROVEEDOR": "gemini"})
    assert (config.principal, config.reserva) == ("gemini", "nvidia")
    sin_reserva = leer_config_ia({"NAVAJA_IA_RESERVA": "ninguno"})
    assert sin_reserva.reserva is None


@pytest.mark.parametrize(
    ("variable", "valor"),
    [
        ("NAVAJA_IA_PROVEEDOR", "otro"),
        ("NAVAJA_IA_PROVEEDOR", "ninguno"),
        ("NAVAJA_IA_RESERVA", "otro"),
        # La reserva debe ser otro proveedor.
        ("NAVAJA_IA_RESERVA", "nvidia"),
        ("NAVAJA_NVIDIA_URL", "http://integrate.example.com/v1"),
        ("NAVAJA_NVIDIA_URL", "https://usuario:clave@integrate.example.com/v1"),
        ("NAVAJA_NVIDIA_URL", "https://integrate.example.com/v1?x=1"),
        ("NAVAJA_NVIDIA_URL", "https://integrate.example.com/v1/"),
        ("NAVAJA_GEMINI_URL", "ftp://generativelanguage.example.com"),
        ("NAVAJA_NVIDIA_MODELO", "../modelo"),
        ("NAVAJA_NVIDIA_MODELO", "a/b/c"),
        # El de Gemini va en la ruta de la URL: sin barras.
        ("NAVAJA_GEMINI_MODELO", "org/modelo"),
        ("NAVAJA_GEMINI_MODELO", "modelo?x=1"),
        ("NAVAJA_IA_TIEMPO_PAGINA_S", "0"),
        ("NAVAJA_IA_TIEMPO_TOTAL_S", "-5"),
        # El tiempo de una página no puede pasar del de toda la conversión.
        ("NAVAJA_IA_TIEMPO_PAGINA_S", "301"),
    ],
)
def test_valores_no_validos_paran_el_arranque(variable: str, valor: str) -> None:
    with pytest.raises(ValueError):
        leer_config_ia({variable: valor})


def test_http_solo_se_admite_en_este_equipo() -> None:
    config = leer_config_ia({"NAVAJA_NVIDIA_URL": "http://127.0.0.1:9999/v1"})
    assert config.nvidia_url == "http://127.0.0.1:9999/v1"


@pytest.mark.parametrize("clave", ["con espacio dentro", "con\ttabulador", "acento-ñ", "a" * 513])
def test_una_clave_no_valida_nombra_la_variable_sin_el_valor(clave: str) -> None:
    with pytest.raises(ValueError) as error:
        leer_config_ia({"NAVAJA_NVIDIA_CLAVE": clave})
    assert "NAVAJA_NVIDIA_CLAVE" in str(error.value)
    assert clave not in str(error.value)
    assert error.value.__cause__ is None and error.value.__context__ is None


def test_un_secreto_no_valido_no_enseña_el_valor() -> None:
    with pytest.raises(ValueError) as error:
        Secreto("mala clave")
    assert "mala clave" not in str(error.value)


def test_la_config_de_ia_es_inmutable() -> None:
    with pytest.raises(AttributeError):
        ConfigIA().principal = "gemini"  # type: ignore[misc]


# --- El tiempo total del modo Preciso frente a la caducidad ----------------------------------


@pytest.mark.parametrize(("caducidad", "intervalo"), [(1, 1), (60, 30), (299, 1)])
def test_sin_claves_los_tiempos_de_ia_no_limitan_la_caducidad(
    tmp_path: Path, caducidad: float, intervalo: float
) -> None:
    """Sin modo Preciso, una caducidad corta es una configuración válida del servidor."""
    Config(carpeta_trabajos=tmp_path, caducidad_s=caducidad, intervalo_limpieza_s=intervalo)


def test_con_una_clave_el_tiempo_total_no_puede_pasar_de_la_caducidad(tmp_path: Path) -> None:
    ia = ConfigIA(gemini_clave=Secreto(CLAVE), tiempo_pagina_s=30, tiempo_total_s=300)
    with pytest.raises(ValueError):
        Config(carpeta_trabajos=tmp_path, ia=ia, caducidad_s=299)
    # El límite exacto vale: la conversión acaba justo cuando caduca el trabajo.
    Config(carpeta_trabajos=tmp_path, ia=ia, caducidad_s=300)
    Config(carpeta_trabajos=tmp_path, ia=ia)  # la caducidad por defecto (870 s)


def test_desde_el_entorno_la_misma_regla(tmp_path: Path) -> None:
    base = {"NAVAJA_CARPETA_TRABAJOS": str(tmp_path), "NAVAJA_CADUCIDAD_S": "100"}
    assert leer_config(base).caducidad_s == 100
    with pytest.raises(ValueError):
        leer_config({**base, "NAVAJA_NVIDIA_CLAVE": CLAVE})
    # Con la caducidad al alcance del tiempo total, arranca.
    leer_config(
        {
            **base,
            "NAVAJA_NVIDIA_CLAVE": CLAVE,
            "NAVAJA_IA_TIEMPO_TOTAL_S": "100",
            "NAVAJA_IA_TIEMPO_PAGINA_S": "60",
        }
    )


# --- Retirar las claves del entorno ----------------------------------------------------------


def test_retirar_claves_quita_solo_las_claves() -> None:
    entorno = {nombre: CLAVE for nombre in VARIABLES_CLAVES}
    entorno["NAVAJA_NVIDIA_MODELO"] = "org/modelo"
    entorno["OTRA"] = "valor"
    retirar_claves_del_entorno(entorno)
    assert entorno == {"NAVAJA_NVIDIA_MODELO": "org/modelo", "OTRA": "valor"}
    retirar_claves_del_entorno(entorno)  # sin claves no falla


def test_las_variables_de_claves_son_las_que_lee_la_config() -> None:
    claves = {nombre: f"{CLAVE}-{n}" for n, nombre in enumerate(VARIABLES_CLAVES)}
    config = leer_config_ia(claves)
    assert config.nvidia_clave is not None and config.gemini_clave is not None
    assert config.nvidia_clave.revelar() == claves["NAVAJA_NVIDIA_CLAVE"]
    assert config.gemini_clave.revelar() == claves["NAVAJA_GEMINI_CLAVE"]
