# Navaja

Caja de herramientas de PDF: una web en español y sin cuentas donde subes un PDF, eliges una herramienta y descargas el resultado. Lo que se pueda procesar en el navegador no sale de tu equipo.

## Estado

En construcción. Por ahora están montados la base del proyecto y el sistema de trabajos del servidor (cola, archivos temporales en memoria y borrado automático); todavía no hay ninguna herramienta de PDF. El avance está en [`docs/tareas.md`](docs/tareas.md) y el diseño en [`docs/arquitectura.md`](docs/arquitectura.md).

Las primeras herramientas previstas son unir PDF, comprimir y convertir PDF a Markdown.

## Ejecutar en local

Web (Node 24 o superior):

```bash
cd apps/web
npm ci
npm run dev
```

API (Python 3.13 y [uv](https://docs.astral.sh/uv/)):

```bash
cd apps/api
uv sync
uv run uvicorn navaja_api.main:app --reload
```

Con Docker (pendiente de comprobar: todavía no se ha construido ni levantado), desde `infra/`, `docker compose up --build` construye las imágenes y sirve la web en http://127.0.0.1:8080.

Comprobaciones:

```bash
cd apps/web && npm run verificar
cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run pytest
```

En cada pull request, la CI de GitHub Actions lanza estas mismas comprobaciones, construye las dos imágenes y prueba los contenedores a través del proxy. Al fusionar en `main`, repite la construcción y la prueba de los contenedores y publica en GHCR las imágenes que acaba de comprobar ([por qué así](docs/decisiones/0003-publicar-las-imagenes-comprobadas.md)).

## Licencia

[AGPL-3.0](LICENSE).
