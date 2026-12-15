# Imagen de la API: FastAPI con uvicorn.
# Se construye con la carpeta `apps/api` como contexto.
# Sin directiva `# syntax=`: el frontend que trae BuildKit ya admite
# `RUN --mount`, y así no se descarga otra imagen sin fijar al construir.

# Imágenes con etiqueta y digest: el digest fija la imagen exacta aunque la
# etiqueta se vuelva a publicar, y Dependabot actualiza los dos.

# uv en una etapa propia y no en `COPY --from=imagen`: así es una línea FROM
# más, que Dependabot y las pruebas ven. Misma versión exacta que en la CI
# (`.github/workflows/ci.yml`); una prueba lo comprueba.
FROM ghcr.io/astral-sh/uv:0.13.11@sha256:1ea230654c80de5037be1cee4885211349a1cbae3606d4d69c9bd975783759e1 AS uv

FROM python:3.13.18-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90 AS construccion
COPY --from=uv /uv /bin/uv
# Bytecode compilado al construir (en ejecución el disco es de solo lectura),
# copias en vez de enlaces (la caché es un montaje que no llega a la imagen) y
# el Python de la imagen, sin descargar otro.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Primero solo las dependencias, para que la capa se reutilice mientras no
# cambie el lock. Sin el grupo dev (pytest, ruff, httpx2).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project --no-editable
COPY pyproject.toml uv.lock ./
COPY src ./src
# `--no-editable`: el paquete se instala dentro del entorno y la imagen final
# no necesita el código fuente.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.13.18-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90 AS ejecucion
# De dónde sale la imagen y su licencia: GHCR la enlaza con el repositorio.
LABEL org.opencontainers.image.source="https://github.com/Solerito/navaja" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
# Ghostscript para la herramienta `comprimir`, solo en la imagen final. Sin los paquetes
# recomendados (documentación, utilidades de X...) y sin las listas de apt, que en ejecución
# no hacen falta. La versión es la de Debian trixie del momento de construir, con sus
# parches de seguridad: fijarla rompería la construcción en cuanto Debian publique otra.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ghostscript \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 1001 navaja \
    && useradd --system --uid 1001 --gid navaja --no-create-home \
       --shell /usr/sbin/nologin navaja
WORKDIR /app
# El entorno queda de root: el proceso lo lee pero no puede cambiarlo.
COPY --from=construccion /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER navaja
EXPOSE 8000
# Sin registros de acceso: escriben la ruta y la consulta completas.
CMD ["uvicorn", "navaja_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
