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

from navaja_api.config import TAMANO_MAXIMO_MB_POR_DEFECTO
from navaja_api.herramientas.registro import VARIABLE_EJEMPLO

API = Path(__file__).resolve().parents[1]
DOCKERFILE = API / "Dockerfile"
DOCKERIGNORE = API / ".dockerignore"
COMPOSE = API.parents[1] / "infra" / "compose.yaml"

# Nombre de archivo inventado que no debe aparecer en la salida del servidor.
NOMBRE = "informe-reservado-ñ-7731.pdf"


def _instrucciones() -> list[tuple[str, str]]:
    """Instrucciones (nombre, argumentos) del Dockerfile, con las líneas `\\` unidas."""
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
    return instrucciones


def _instrucciones_etapa_final() -> list[tuple[str, str]]:
    """Instrucciones (nombre, argumentos) de la última etapa del Dockerfile."""
    instrucciones = _instrucciones()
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


def _imagenes_from() -> list[str]:
    """Imágenes de las líneas FROM del Dockerfile, sin las que son etapas previas."""
    etapas: set[str] = set()
    imagenes = []
    for linea in DOCKERFILE.read_text("utf-8").splitlines():
        coincidencia = re.match(
            r"\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", linea, re.IGNORECASE
        )
        if not coincidencia:
            continue
        imagen, etapa = coincidencia.groups()
        if imagen.lower() not in etapas:
            imagenes.append(imagen)
        if etapa:
            etapas.add(etapa.lower())
    return imagenes


def test_las_imagenes_base_llevan_etiqueta_y_digest() -> None:
    # La etiqueta para leerla y el digest para fijar la imagen exacta.
    imagenes = _imagenes_from()
    assert any(imagen.startswith("ghcr.io/astral-sh/uv:") for imagen in imagenes)
    for imagen in imagenes:
        assert re.fullmatch(r"[^\s@]+:[^\s@]+@sha256:[0-9a-f]{64}", imagen), imagen


def test_copy_from_y_mount_from_solo_usan_etapas_anteriores() -> None:
    # Una imagen en `COPY --from=` o en `RUN --mount=...,from=` no pasaría por
    # las líneas FROM: ni digest comprobado ni Dependabot. Los indicadores
    # pueden ir en cualquier orden (`COPY --link --from=`) y partidos con `\`.
    etapas: set[str] = set()
    origenes = []
    for nombre, argumentos in _instrucciones():
        if nombre == "FROM":
            if etapa := re.search(r"\sAS\s+(\S+)$", argumentos, re.IGNORECASE):
                etapas.add(etapa.group(1).lower())
            continue
        patron = r"--mount=\S*?\bfrom=([^,\s]+)" if nombre == "RUN" else r"--from=(\S+)"
        for origen in re.findall(patron, argumentos, re.IGNORECASE):
            origenes.append(origen)
            assert origen.lower() in etapas, origen
    assert origenes


def test_sin_directiva_syntax() -> None:
    # `# syntax=` descargaría al construir un frontend de BuildKit sin fijar.
    texto = DOCKERFILE.read_text("utf-8")
    assert not re.search(r"^\s*#\s*syntax\s*=", texto, re.IGNORECASE | re.MULTILINE)


def test_la_etapa_final_lleva_el_origen_y_la_licencia_del_repo() -> None:
    etiquetas = " ".join(arg for nombre, arg in _instrucciones_etapa_final() if nombre == "LABEL")
    assert 'org.opencontainers.image.source="https://github.com/Solerito/navaja"' in etiquetas
    licencia = re.search(r'org\.opencontainers\.image\.licenses="([^"]+)"', etiquetas)
    assert licencia
    assert re.fullmatch(r"AGPL-3\.0-(only|or-later)", licencia.group(1))
    texto_licencia = (API.parents[1] / "LICENSE").read_text("utf-8")
    assert re.search(r"GNU AFFERO GENERAL PUBLIC LICENSE\s+Version 3,", texto_licencia)


def test_caddy_limita_el_cuerpo_de_la_api_algo_por_encima_del_limite_de_la_api() -> None:
    # La API corta antes con su 413 en JSON; el tope de Caddy es la red de seguridad.
    caddy = (API.parents[1] / "infra" / "Caddyfile").read_text("utf-8")
    sin_comentarios = "\n".join(linea.split("#")[0] for linea in caddy.splitlines())
    # El primer `handle /api/*` es el de las peticiones; el segundo, el de `handle_errors`.
    inicio = sin_comentarios.index("handle /api/* {")
    bloque = sin_comentarios[inicio : sin_comentarios.index("reverse_proxy", inicio)]
    tope = re.search(r"request_body \{\s*max_size (\d+)MiB\s*\}", bloque)
    assert tope, "Falta request_body { max_size ...MiB } antes de reverse_proxy en /api/*"
    assert TAMANO_MAXIMO_MB_POR_DEFECTO < int(tope.group(1)) <= TAMANO_MAXIMO_MB_POR_DEFECTO + 4


def test_caddy_no_corta_las_descargas_largas() -> None:
    # En Go, `read_body` (ReadTimeout) y `write` (WriteTimeout) cuentan desde el principio de la
    # petición: al vencer cortarían una descarga lenta, y el trabajo se borra al acabar la
    # descarga, vaya bien o no. La subida lenta la corta la API (NAVAJA_TIEMPO_SUBIDA_S).
    caddy = (API.parents[1] / "infra" / "Caddyfile").read_text("utf-8")
    sin_comentarios = "\n".join(linea.split("#")[0] for linea in caddy.splitlines())
    assert not re.search(r"\b(timeouts|read_body|write)\b", sin_comentarios)


def test_la_herramienta_de_ejemplo_solo_se_publica_en_local() -> None:
    infra = API.parents[1] / "infra"
    for nombre in ("compose.yaml", "compose.prod.yaml"):
        assert VARIABLE_EJEMPLO not in (infra / nombre).read_text("utf-8"), nombre
    local = (infra / "compose.override.yaml").read_text("utf-8")
    assert re.search(rf'^\s+{VARIABLE_EJEMPLO}: "1"$', local, re.M)


def test_la_imagen_no_permite_arrancar_sin_landlock() -> None:
    # Ni en un ENV ni en ningún otro sitio: quien la quiera la pone a propósito al desplegar.
    assert "NAVAJA_PERMITIR_SIN_LANDLOCK" not in DOCKERFILE.read_text("utf-8")


def _runs_etapa_final() -> list[str]:
    return [arg for nombre, arg in _instrucciones_etapa_final() if nombre == "RUN"]


def test_ghostscript_se_instala_en_la_imagen_final_sin_recomendados() -> None:
    # `comprimir` lanza `gs`: debe estar en la imagen que corre, no solo en la de construir.
    instalaciones = [orden for orden in _runs_etapa_final() if "apt-get install" in orden]
    assert len(instalaciones) == 1
    [orden] = instalaciones
    assert re.search(r"apt-get install -y --no-install-recommends ghostscript(\s|$)", orden)
    # Las listas de apt no se quedan en la capa.
    assert "rm -rf /var/lib/apt/lists/*" in orden
    assert orden.index("apt-get update") < orden.index("apt-get install")


def test_ghostscript_se_instala_como_root_antes_de_cambiar_de_usuario() -> None:
    nombres = [nombre for nombre, _ in _instrucciones_etapa_final()]
    instrucciones = _instrucciones_etapa_final()
    instalar = next(
        i
        for i, (nombre, arg) in enumerate(instrucciones)
        if nombre == "RUN" and "ghostscript" in arg
    )
    assert instalar < nombres.index("USER")
    # Nada de apt después de cambiar de usuario (ni de `sudo`).
    despues = " ".join(arg for _, arg in instrucciones[nombres.index("USER") :])
    assert "apt-get" not in despues
    assert "sudo" not in DOCKERFILE.read_text("utf-8")
