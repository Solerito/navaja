# syntax=docker/dockerfile:1

# Imagen de la API: FastAPI con uvicorn.
# Se construye con la carpeta `apps/api` como contexto.

FROM python:3.13.18-slim-trixie AS construccion
# La misma serie de uv que en local (0.12.x), con versión exacta.
COPY --from=ghcr.io/astral-sh/uv:0.12.15 /uv /bin/uv
# Bytecode compilado al construir (en ejecución el disco es de solo lectura),
# copias en vez de enlaces (la caché es un montaje que no llega a la imagen) y
# el Python de la imagen, sin descargar otro.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Primero solo las dependencias, para que la capa se reutilice mientras no
# cambie el lock. Sin el grupo dev (pytest, ruff, httpx).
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

FROM python:3.13.18-slim-trixie AS ejecucion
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
