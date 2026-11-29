"""Endurecimiento del servidor, publicación de la herramienta de ejemplo y códigos de la API."""

import re
import subprocess
import sys
from typing import Any, get_args

import pytest

from navaja_api.herramientas.registro import HERRAMIENTAS, VARIABLE_EJEMPLO, obtener
from navaja_api.herramientas.tipos import CodigoError
from navaja_api.seguridad.proceso import impedir_volcados
from navaja_api.trabajos.estados import CodigoErrorApi


def _literales(tipo: Any) -> set[str]:
    """Todos los literales de un `Literal` o de una unión de varios."""
    resultado: set[str] = set()
    for argumento in get_args(tipo):
        if isinstance(argumento, str):
            resultado.add(argumento)
        else:
            resultado |= _literales(argumento)
    return resultado


def test_los_codigos_de_la_api_incluyen_los_de_la_herramienta_y_van_en_kebab_case() -> None:
    codigos = _literales(CodigoErrorApi)
    assert _literales(CodigoError) <= codigos
    assert {"cola-llena", "subida-lenta", "ruta-no-encontrada", "metodo-no-admitido"} <= codigos
    for codigo in codigos:
        assert re.fullmatch(r"[a-z]+(-[a-z]+)*", codigo), codigo


def test_la_herramienta_de_ejemplo_solo_con_la_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    assert obtener("ejemplo-servidor") is HERRAMIENTAS["ejemplo-servidor"]
    for valor in ("0", "", "true", "si"):
        monkeypatch.setenv(VARIABLE_EJEMPLO, valor)
        assert obtener("ejemplo-servidor") is None
    monkeypatch.delenv(VARIABLE_EJEMPLO)
    assert obtener("ejemplo-servidor") is None
    # Sigue en el registro: las pruebas de contrato la recorren igual.
    assert "ejemplo-servidor" in HERRAMIENTAS


@pytest.mark.skipif(sys.platform == "linux", reason="Fuera de Linux no hace nada")
def test_fuera_de_linux_impedir_volcados_no_hace_nada() -> None:
    assert impedir_volcados() is False


@pytest.mark.skipif(sys.platform != "linux", reason="PR_SET_DUMPABLE solo existe en Linux")
def test_en_linux_el_servidor_queda_sin_volcados() -> None:
    # En otro proceso, para no cambiar el de las pruebas.
    codigo = (
        "import ctypes\n"
        "from navaja_api.seguridad.proceso import impedir_volcados\n"
        "ok = impedir_volcados()\n"
        "print(ok, ctypes.CDLL(None).prctl(3, 0, 0, 0, 0))\n"
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=30
    ).stdout
    assert salida.split() == ["True", "0"]
