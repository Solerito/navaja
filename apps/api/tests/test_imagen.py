"""La imagen de Docker de la API: cómo arranca, con qué usuario y su comprobación de salud.

Aquí no se construye la imagen (hace falta Docker). Se leen el `Dockerfile` y
`infra/compose.yaml` y se ejecutan sus comandos tal cual en este equipo: el
`CMD` de la imagen con otro puerto y la comprobación de salud de `api`.
"""

import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
DOCKERFILE = API / "Dockerfile"
DOCKERIGNORE = API / ".dockerignore"
COMPOSE = API.parents[1] / "infra" / "compose.yaml"

# Nombre de archivo inventado que no debe aparecer en la salida del servidor.
NOMBRE = "informe-reservado-ñ-7731.pdf"


def _instrucciones_etapa_final() -> list[tuple[str, str]]:
    """Instrucciones (nombre, argumentos) de la última etapa del Dockerfile."""
    texto = DOCKERFILE.read_text(encoding="utf-8")
    sin_comentarios = "\n".join(
        linea for linea in texto.splitlines() if not linea.lstrip().startswith("#")
    )
    unidas = re.sub(r"\\\n", " ", sin_comentarios)
    instrucciones = []
    for linea in unidas.splitlines():
        if linea.strip():
            nombre, _, argumentos = linea.strip().partition(" ")
            instrucciones.append((nombre.upper(), argumentos.strip()))
    ultimo_from = max(i for i, (nombre, _) in enumerate(instrucciones) if nombre == "FROM")
    return instrucciones[ultimo_from:]


def _cmd() -> list[str]:
    cmds = [arg for nombre, arg in _instrucciones_etapa_final() if nombre == "CMD"]
    assert len(cmds) == 1, "La etapa final debe tener un solo CMD"
    # Forma exec (lista JSON): sin shell de por medio.
    return json.loads(cmds[0])


def _comprobacion_de_salud() -> str:
    """El código Python de la comprobación de salud de `api` en compose.yaml."""
    coincidencias = re.findall(r'"(import urllib\.request;[^"]*)"', COMPOSE.read_text("utf-8"))
    assert len(coincidencias) == 1
    return coincidencias[0]


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _salud(puerto: int) -> int:
    """Ejecuta la comprobación de salud contra `puerto` y devuelve el código de salida."""
    codigo = _comprobacion_de_salud().replace("127.0.0.1:8000", f"127.0.0.1:{puerto}")
    return subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, timeout=20
    ).returncode


def _esperar(puerto: int, proceso: subprocess.Popen[str]) -> None:
    limite = time.monotonic() + 20
    while time.monotonic() < limite:
        assert proceso.poll() is None, "uvicorn terminó antes de arrancar"
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/salud", timeout=1)
            return
        except OSError:
            time.sleep(0.1)
    pytest.fail("uvicorn no arrancó a tiempo")


@pytest.fixture
def servidor() -> Iterator[tuple[int, subprocess.Popen[str]]]:
    """uvicorn con los argumentos del CMD de la imagen, en 127.0.0.1 y otro puerto."""
    cmd = _cmd()
    assert cmd[0] == "uvicorn"
    argumentos = cmd[1:]
    puerto = _puerto_libre()
    argumentos[argumentos.index("--port") + 1] = str(puerto)
    # 127.0.0.1 en vez de 0.0.0.0: en este equipo no hace falta escuchar fuera.
    argumentos[argumentos.index("--host") + 1] = "127.0.0.1"
    proceso = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", *argumentos],
        cwd=API,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    try:
        _esperar(puerto, proceso)
        yield puerto, proceso
    finally:
        # Si la prueba no lo ha parado ya, se para aquí.
        if proceso.poll() is None:
            proceso.terminate()
            proceso.communicate(timeout=10)


def test_el_servidor_no_escribe_la_ruta_ni_la_consulta(
    servidor: tuple[int, subprocess.Popen[str]],
) -> None:
    puerto, proceso = servidor
    consulta = urllib.parse.quote(NOMBRE)
    for ruta in (f"/api/salud?archivo={consulta}", f"/api/{consulta}?nombre={consulta}"):
        # El 404 de la segunda también debe quedar fuera de la salida.
        with contextlib.suppress(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{puerto}{ruta}", timeout=3)
    proceso.terminate()
    salida, _ = proceso.communicate(timeout=10)

    assert "Uvicorn running" in salida  # La salida se captura de verdad.
    assert "informe-reservado" not in salida
    assert consulta not in salida
    assert "/api/salud" not in salida


def test_la_comprobacion_de_salud_sale_bien_con_el_servidor_en_marcha(
    servidor: tuple[int, subprocess.Popen[str]],
) -> None:
    puerto, _ = servidor
    assert _salud(puerto) == 0


def test_la_comprobacion_de_salud_falla_sin_servidor() -> None:
    assert _salud(_puerto_libre()) == 1


def test_la_api_no_corre_como_root() -> None:
    usuarios = [arg for nombre, arg in _instrucciones_etapa_final() if nombre == "USER"]
    assert usuarios, "La etapa final no declara USER: correría como root"
    usuario = usuarios[-1].split(":")[0]
    assert usuario not in {"root", "0"}


def test_el_cmd_usa_el_puerto_de_la_comprobacion_de_salud() -> None:
    cmd = _cmd()
    puerto = cmd[cmd.index("--port") + 1]
    assert f"127.0.0.1:{puerto}/api/salud" in _comprobacion_de_salud()
    # Dentro del contenedor debe escuchar en todas las interfaces: el proxy
    # llega desde otro contenedor.
    assert cmd[cmd.index("--host") + 1] == "0.0.0.0"


def test_el_contexto_de_la_imagen_deja_fuera_secretos_y_pruebas() -> None:
    reglas = {
        linea.strip()
        for linea in DOCKERIGNORE.read_text("utf-8").splitlines()
        if linea.strip() and not linea.startswith("#")
    }
    assert {".env", ".env.*", "tests/"} <= reglas


def test_el_contexto_deja_fuera_secretos_tambien_en_subcarpetas() -> None:
    reglas = {
        linea.strip()
        for linea in DOCKERIGNORE.read_text("utf-8").splitlines()
        if linea.strip() and not linea.startswith("#")
    }
    assert {"**/.env", "**/.env.*", "**/*.pem", "**/*.key"} <= reglas


def test_uv_sync_exige_que_el_lock_este_al_dia() -> None:
    # `--locked` falla si `uv.lock` no cuadra con `pyproject.toml`; `--frozen`
    # usaría el lock sin comprobarlo. Sin el grupo dev en ninguno de los pasos.
    sincronizaciones = re.findall(
        r"uv sync[^\n]*", DOCKERFILE.read_text("utf-8").replace("\\n", " ")
    )
    assert len(sincronizaciones) == 2
    for orden in sincronizaciones:
        assert "--locked" in orden
        assert "--frozen" not in orden
        assert "--no-dev" in orden
