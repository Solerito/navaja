"""La clave del proveedor de IA no llega a los trabajos, y la IA no se llama desde ellos.

Los trabajos leen PDF de desconocidos y corren sin sockets (decisión 0006): la IA se llama
siempre desde el proceso del servidor. Y nacen con una copia del entorno del servidor, así que
las claves se retiran antes de que pueda nacer el primero.
"""

import ast
import os
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from navaja_api.config import VARIABLES_CLAVES, Config, ConfigIA, Secreto
from navaja_api.main import crear_app, exigir_volcados_impedidos
from navaja_api.seguridad.aislamiento import AislamientoNoDisponible
from navaja_api.trabajos.gestor import GestorTrabajos

CLAVE = "clave-de-prueba-que-no-debe-llegar-a-un-trabajo-9054"


def _poner_claves(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in VARIABLES_CLAVES:
        monkeypatch.setenv(nombre, CLAVE)


def _claves_en_el_entorno() -> list[str]:
    return [nombre for nombre in VARIABLES_CLAVES if nombre in os.environ]


def _claves_que_ve_un_proceso_nuevo() -> list[str]:
    """Lo que hereda un proceso hijo: lo mismo que el contexto `spawn` de la cola, que parte de
    una copia de `os.environ` en el momento de arrancar."""
    salida = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import os, sys; print(sorted(k for k in os.environ if k.endswith('_CLAVE')))",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    valor = ast.literal_eval(salida.stdout.strip())
    assert isinstance(valor, list)
    return [str(elemento) for elemento in valor]


def test_las_claves_dejan_de_estar_en_el_entorno_al_arrancar_con_una_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poner_claves(monkeypatch)
    assert _claves_en_el_entorno() == list(VARIABLES_CLAVES)

    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "trabajos"))):
        assert _claves_en_el_entorno() == []
        assert _claves_que_ve_un_proceso_nuevo() == []


def test_las_claves_dejan_de_estar_en_el_entorno_al_arrancar_leyendo_el_entorno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El camino de producción: `crear_app()` sin config lee las variables al arrancar, y solo
    después las retira. Si `leer_config` ya no las viera, la config no tendría clave."""
    _poner_claves(monkeypatch)
    monkeypatch.setenv("NAVAJA_CARPETA_TRABAJOS", str(tmp_path / "trabajos"))

    with TestClient(crear_app()):
        assert _claves_en_el_entorno() == []
        assert _claves_que_ve_un_proceso_nuevo() == []


def test_las_claves_se_retiran_antes_de_poder_arrancar_ningun_trabajo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El primer trabajo solo puede nacer después de `GestorTrabajos.iniciar`."""
    _poner_claves(monkeypatch)
    vistas: list[list[str]] = []
    iniciar = GestorTrabajos.iniciar

    async def iniciar_y_mirar(self: GestorTrabajos) -> None:
        vistas.append(_claves_en_el_entorno())
        await iniciar(self)

    monkeypatch.setattr(GestorTrabajos, "iniciar", iniciar_y_mirar)

    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "trabajos"))):
        pass
    assert vistas == [[]]


def test_un_trabajo_de_verdad_no_ve_las_claves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_de_prueba: Callable[..., Path]
) -> None:
    """De punta a punta: con las claves puestas, un trabajo corre y termina bien, y el entorno
    del servidor sigue sin ellas cuando ya ha nacido el proceso del trabajo."""
    _poner_claves(monkeypatch)
    pdf = pdf_de_prueba().read_bytes()
    with TestClient(crear_app(Config(carpeta_trabajos=tmp_path / "trabajos"))) as cliente:
        respuesta = cliente.post(
            "/api/trabajos",
            params={"herramienta": "ejemplo-servidor"},
            content=pdf,
            headers={"Content-Type": "application/pdf"},
        )
        assert respuesta.status_code == 202
        id_trabajo = respuesta.json()["id"]
        estado = ""
        limite = time.monotonic() + 30
        while estado not in ("terminado", "error") and time.monotonic() < limite:
            estado = cliente.get(f"/api/trabajos/{id_trabajo}").json()["estado"]
            time.sleep(0.05)
        assert estado == "terminado"
        assert _claves_en_el_entorno() == []
        assert _claves_que_ve_un_proceso_nuevo() == []


def test_lo_que_carga_el_proceso_de_un_trabajo_no_importa_el_paquete_ia() -> None:
    """El proceso de un trabajo carga `navaja_api.trabajos.proceso` y el registro de
    herramientas (con todas las herramientas), antes de aislarse. Nada de eso puede traer
    `navaja_api.ia`: ahí están el cliente HTTP y las claves, y el trabajo no tiene sockets."""
    codigo = textwrap.dedent(
        """
        import sys
        import navaja_api.trabajos.proceso
        from navaja_api.herramientas.registro import HERRAMIENTAS
        import navaja_api.herramientas.comprimir
        import navaja_api.herramientas.ejemplo_servidor
        from navaja_api.herramientas.pdf_a_markdown import pdf_a_markdown, rapido
        print(sorted(m for m in sys.modules if m.split(".")[:2] == ["navaja_api", "ia"]))
        """
    )
    salida = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, check=True, timeout=60
    )
    assert salida.stdout.strip() == "[]"


def _config_con_clave(tmp_path: Path) -> Config:
    return Config(carpeta_trabajos=tmp_path / "trabajos", ia=ConfigIA(nvidia_clave=Secreto(CLAVE)))


def test_en_linux_con_claves_y_sin_poder_impedir_volcados_la_api_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`unsetenv` no borra `/proc/<pid>/environ`: sin proceso no volcable, otro proceso del
    mismo usuario leería las claves. El mensaje es fijo y no lleva la clave."""
    monkeypatch.setattr("navaja_api.main.impedir_volcados", lambda: False)
    original = exigir_volcados_impedidos
    monkeypatch.setattr(
        "navaja_api.main.exigir_volcados_impedidos",
        lambda config, impedidos: original(config, impedidos, "linux"),
    )
    app = crear_app(_config_con_clave(tmp_path))
    with pytest.raises(AislamientoNoDisponible) as error, TestClient(app):
        pass
    assert CLAVE not in str(error.value)
    assert not (tmp_path / "trabajos").exists()


@pytest.mark.parametrize(
    ("sistema", "impedidos", "con_clave", "falla"),
    [
        ("linux", False, True, True),
        ("linux", True, True, False),
        ("linux", False, False, False),
        ("win32", False, True, False),
        ("darwin", False, True, False),
    ],
)
def test_solo_falla_en_linux_con_claves_y_sin_volcados_impedidos(
    tmp_path: Path, sistema: str, impedidos: bool, con_clave: bool, falla: bool
) -> None:
    ia = ConfigIA(nvidia_clave=Secreto(CLAVE) if con_clave else None)
    config = Config(carpeta_trabajos=tmp_path, ia=ia)
    if falla:
        with pytest.raises(AislamientoNoDisponible):
            exigir_volcados_impedidos(config, impedidos, sistema)
    else:
        exigir_volcados_impedidos(config, impedidos, sistema)
