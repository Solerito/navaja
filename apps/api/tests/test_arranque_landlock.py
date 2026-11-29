"""Intentos de romper la exigencia de Landlock al arrancar: valores raros de
`NAVAJA_PERMITIR_SIN_LANDLOCK`, ABI negativas, enormes o que fallan al consultarse, el borde 5/6,
el arranque de la app entera (que debe fallar antes de aceptar peticiones) y otros sistemas.

La ABI y el sistema se simulan: el kernel de verdad solo se mira en la CI. Para que solo el
gestor crea que está en Linux, se cambia su `sys` por un sustituto (cambiar `sys.platform`
haría que el resto del arranque intentara usar llamadas de Linux en otro sistema).
"""

import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from navaja_api.config import Config, leer_config
from navaja_api.main import crear_app
from navaja_api.seguridad import aislamiento
from navaja_api.seguridad.aislamiento import ABI_ALCANCE, AislamientoNoDisponible
from navaja_api.trabajos import gestor as modulo_gestor
from navaja_api.trabajos.gestor import GestorTrabajos

VARIABLE = "NAVAJA_PERMITIR_SIN_LANDLOCK"


def _simular(monkeypatch: pytest.MonkeyPatch, abi: int, *, sistema: str = "linux") -> None:
    """El gestor ve `sistema` y la ABI `abi`; con filtro de seccomp, para no mezclar avisos."""
    monkeypatch.setattr(modulo_gestor, "sys", SimpleNamespace(platform=sistema))
    monkeypatch.setattr(modulo_gestor, "version_landlock", lambda: abi)
    monkeypatch.setattr(modulo_gestor, "hay_filtro_seccomp", lambda: True)


def _gestor(tmp_path: Path, permitir: bool) -> GestorTrabajos:
    return GestorTrabajos(
        Config(carpeta_trabajos=tmp_path / "base", permitir_sin_landlock=permitir)
    )


def _app(tmp_path: Path, permitir: bool) -> TestClient:
    return TestClient(
        crear_app(Config(carpeta_trabajos=tmp_path / "base", permitir_sin_landlock=permitir))
    )


# --- La variable --------------------------------------------------------------------------------


def _entorno(tmp_path: Path, **variables: str) -> dict[str, str]:
    return {"NAVAJA_CARPETA_TRABAJOS": str(tmp_path), **variables}


def test_sin_la_variable_no_se_permite(tmp_path: Path) -> None:
    assert leer_config(_entorno(tmp_path)).permitir_sin_landlock is False


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(" 1 ", True), ("1\n", True), ("\t1", True), (" 0 ", False), ("   ", False)],
)
def test_los_espacios_alrededor_de_la_variable_no_cuentan(
    valor: str, esperado: bool, tmp_path: Path
) -> None:
    # Un `.env` con un espacio o un salto de línea de más no cambia lo que se pide.
    assert leer_config(_entorno(tmp_path, **{VARIABLE: valor})).permitir_sin_landlock is esperado


@pytest.mark.parametrize(
    "valor", ["TRUE", "True", "false", "FALSE", "no", "on", "off", "01", "-1", "1.0", "1 1", "１"]
)
def test_un_valor_dudoso_de_la_variable_no_arranca_ni_se_repite(valor: str, tmp_path: Path) -> None:
    # Ni un «false» se toma por «no»: cualquier cosa que no sea 0 o 1 para el arranque.
    with pytest.raises(ValueError, match=VARIABLE) as error:
        leer_config(_entorno(tmp_path, **{VARIABLE: valor}))
    assert str(error.value) == f"{VARIABLE} debe ser 0 o 1."


# --- La consulta de la ABI ----------------------------------------------------------------------


class _LibcFalsa:
    def __init__(self, devuelve: int) -> None:
        self.devuelve = devuelve

    def syscall(self, *_: object) -> int:
        return self.devuelve


@pytest.mark.parametrize("devuelto", [-1, -38, -(2**31)])
def test_una_respuesta_negativa_del_kernel_es_que_no_hay_landlock(
    devuelto: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # landlock_create_ruleset devuelve -1 (ENOSYS u EOPNOTSUPP) sin Landlock.
    monkeypatch.setattr(aislamiento, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(aislamiento, "_libc", lambda: _LibcFalsa(devuelto))
    assert aislamiento.version_landlock() == 0


@pytest.mark.parametrize("error", [OSError("libc"), AttributeError("syscall")])
def test_si_no_se_puede_preguntar_al_kernel_es_que_no_hay_landlock(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla() -> object:
        raise error

    monkeypatch.setattr(aislamiento, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(aislamiento, "_libc", falla)
    assert aislamiento.version_landlock() == 0


def test_una_abi_enorme_se_toma_tal_cual(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aislamiento, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(aislamiento, "_libc", lambda: _LibcFalsa(2**40))
    assert aislamiento.version_landlock() == 2**40


def test_fuera_de_linux_no_se_pregunta_al_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_llamar() -> object:
        raise AssertionError("No debe cargar la libc fuera de Linux")

    monkeypatch.setattr(aislamiento, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(aislamiento, "_libc", no_llamar)
    assert aislamiento.version_landlock() == 0


# --- La comprobación del gestor -----------------------------------------------------------------


@pytest.mark.parametrize("abi", [-1, -(2**31)])
def test_una_abi_negativa_no_arranca_sin_la_variable(
    abi: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Por si `version_landlock` dejara de recortar a 0: tampoco debe pasar por buena.
    _simular(monkeypatch, abi)
    with pytest.raises(AislamientoNoDisponible, match=VARIABLE):
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()


@pytest.mark.parametrize("abi", [ABI_ALCANCE, 7, 2**31, 2**40])
def test_una_abi_de_6_o_enorme_arranca_sin_la_variable_ni_avisos(
    abi: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _simular(monkeypatch, abi)
    with caplog.at_level(logging.WARNING, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()
    assert caplog.text == ""


def test_si_la_consulta_de_la_abi_falla_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Un fallo inesperado al preguntar no puede tomarse por un «sí»: el arranque se para.
    def falla() -> int:
        raise RuntimeError("fallo inesperado")

    _simular(monkeypatch, 6)
    monkeypatch.setattr(modulo_gestor, "version_landlock", falla)
    with pytest.raises(RuntimeError):
        _gestor(tmp_path, permitir=True).comprobar_aislamiento()


@pytest.mark.parametrize("abi", [4, 5])
def test_con_la_variable_y_abi_4_o_5_avisa_de_las_senales_sin_ruta(
    abi: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _simular(monkeypatch, abi)
    with caplog.at_level(logging.INFO, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=True).comprobar_aislamiento()
    assert caplog.messages == [
        f"Landlock: ABI {abi}.",
        "Landlock sin señales: los trabajos pueden mandar señales al servidor.",
    ]
    assert all(r.levelno == logging.WARNING for r in caplog.records[1:])


@pytest.mark.parametrize("sistema", ["win32", "darwin", "linux2", "freebsd14"])
@pytest.mark.parametrize("abi", [0, 3, 5])
def test_fuera_de_linux_no_se_exige_ni_se_registra_nada(
    sistema: str,
    abi: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _simular(monkeypatch, abi, sistema=sistema)
    monkeypatch.setattr(modulo_gestor, "hay_filtro_seccomp", lambda: False)
    with caplog.at_level(logging.DEBUG, logger="navaja.trabajos"):
        _gestor(tmp_path, permitir=False).comprobar_aislamiento()
    assert caplog.records == []


# --- El arranque de la app entera ---------------------------------------------------------------


@pytest.mark.parametrize("abi", [0, 5])
def test_con_abi_menor_que_6_la_app_no_llega_a_aceptar_peticiones(
    abi: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    _simular(monkeypatch, abi)
    (tmp_path / "base").mkdir(mode=0o700)
    # Lo que quedara de otra ejecución no se toca: la comprobación va antes que la carpeta.
    resto = tmp_path / "base" / "resto"
    resto.write_bytes(b"x")
    with (
        caplog.at_level(logging.INFO),
        pytest.raises(AislamientoNoDisponible, match=VARIABLE) as error,
        _app(tmp_path, permitir=False),
    ):
        pytest.fail("La app no debe arrancar")
    assert str(tmp_path) not in str(error.value)
    assert error.value.__cause__ is None
    assert resto.exists()
    salida, errores = capfd.readouterr()
    for texto in (caplog.text, salida, errores):
        assert str(tmp_path) not in texto


def test_con_abi_6_la_app_arranca_y_atiende(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _simular(monkeypatch, ABI_ALCANCE)
    with _app(tmp_path, permitir=False) as cliente:
        assert cliente.get("/api/salud").status_code == 200


def test_con_abi_5_y_la_variable_la_app_arranca_y_avisa_sin_rutas(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    # Sin `config`: la variable se lee al arrancar, como en el contenedor.
    _simular(monkeypatch, 5)
    monkeypatch.setenv("NAVAJA_CARPETA_TRABAJOS", str(tmp_path / "base"))
    monkeypatch.setenv(VARIABLE, "1")
    with (
        caplog.at_level(logging.INFO, logger="navaja.trabajos"),
        TestClient(crear_app()) as cliente,
    ):
        assert cliente.get("/api/salud").status_code == 200
    assert "Landlock sin señales" in caplog.text
    salida, errores = capfd.readouterr()
    assert "Landlock sin señales" in errores
    for texto in (caplog.text, salida, errores):
        assert str(tmp_path) not in texto


def test_con_un_valor_dudoso_de_la_variable_la_app_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _simular(monkeypatch, 5)
    monkeypatch.setenv("NAVAJA_CARPETA_TRABAJOS", str(tmp_path / "base"))
    monkeypatch.setenv(VARIABLE, "true")
    with pytest.raises(ValueError, match=VARIABLE), TestClient(crear_app()):
        pytest.fail("La app no debe arrancar")
    assert not (tmp_path / "base").exists()


# --- El kernel de la CI -------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "linux", reason="Landlock solo va en Linux")
def test_en_la_ci_el_kernel_tiene_landlock_con_abi_6() -> None:
    # Sin ABI 6 no arranca ninguna app de las pruebas: mejor un fallo claro que cientos. Además,
    # las pruebas de Landlock de `test_aislamiento.py` se saltarían sin avisar.
    if os.environ.get("CI"):
        abi = aislamiento.version_landlock()
        assert abi >= ABI_ALCANCE, f"En la CI el kernel debe tener Landlock con ABI 6 (tiene {abi})"
