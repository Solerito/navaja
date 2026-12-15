# Navaja

Caja de herramientas de PDF: una web en español y sin cuentas donde subes un PDF, eliges una herramienta y descargas el resultado. Lo que se pueda procesar en el navegador no sale de tu equipo.

## Estado

En construcción. Están montados la base del proyecto, el sistema de trabajos del servidor (cola, archivos temporales en memoria y borrado automático) y tres herramientas:

- Unir PDF, entera en el navegador: los archivos no salen de tu equipo y se ordenan con miniaturas, arrastrando (también en pantallas táctiles) o con flechas. Si un archivo está dañado o protegido (también si solo tiene restricciones, como en el servidor), dice cuál es; y avisa antes de empezar si el total puede no caber en la memoria del equipo.
- Comprimir, en el servidor con Ghostscript y en tres niveles; devuelve el original si no consigue reducirlo. Cada trabajo se procesa aislado de los demás ([por qué así](docs/decisiones/0006-aislar-los-trabajos-con-landlock-y-seccomp.md)). Antes de comprimir, el servidor comprueba que el PDF se puede leer, que no está protegido, ni siquiera solo con restricciones ([por qué](docs/decisiones/0007-rechazar-cualquier-pdf-cifrado.md)), y que no pasa de 300 páginas; si el PDF tenía una firma digital, avisa de que en el comprimido ya no vale.
- PDF a Markdown (modo Rápido), en el servidor con PyMuPDF4LLM y su modelo de maquetación, sin GPU y sin mandar nada fuera ([por qué así](docs/decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md)). Saca títulos, listas, tablas sencillas e imágenes, y devuelve un `.md` o, si hay imágenes, un `.zip` con el `.md` y una carpeta con ellas, con un nombre nuevo en cada conversión para que dos documentos en la misma carpeta de Obsidian no se pisen. Las imágenes se enlazan con Markdown estándar o con la forma de Obsidian (`![[...]]`), o se dejan fuera y sale solo el `.md`. Debajo de la descarga hay una vista previa y un botón para copiar el Markdown, que leen en el navegador el archivo ya descargado ([por qué así](docs/decisiones/0009-vista-previa-con-markdown-it-y-lector-de-zip-propio.md)). El texto del PDF nunca sale como enlace, imagen remota, HTML o consulta de Obsidian que se active al abrirlo, ni en el archivo ni en la vista previa. Admite hasta 150 páginas. No hace OCR: si el PDF es un escaneado da un error, y si solo algunas páginas lo son, avisa de que su texto no se ha podido leer.

Lo siguiente es comparar modelos para el modo Preciso con cinco PDF y elegir uno. El avance está en [`docs/tareas.md`](docs/tareas.md) y el diseño en [`docs/arquitectura.md`](docs/arquitectura.md).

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

Comprimir necesita Ghostscript (`gs`) instalado; PDF a Markdown no necesita nada más que lo que instala `uv sync`. En Linux, la API no arranca si el kernel no tiene Landlock, que aísla los trabajos, o si lo tiene con una ABI anterior a la 6: hace falta un kernel 6.12 o posterior, en x86_64 o aarch64. Para probarla igualmente en una máquina así, `NAVAJA_PERMITIR_SIN_LANDLOCK=1`. Las pruebas de la API en Linux también necesitan Landlock ABI 6 (kernel 6.12 o posterior).

Con Docker (lo comprueba la CI; en local aún no se ha probado), desde `infra/`, `docker compose up --build` construye las imágenes y sirve la web en http://127.0.0.1:8080.

Comprobaciones:

```bash
cd apps/web && npm run verificar
cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run pytest
```

En cada pull request, la CI de GitHub Actions lanza estas mismas comprobaciones, construye las dos imágenes y prueba los contenedores a través del proxy. Al fusionar en `main`, repite la construcción y la prueba de los contenedores y publica en GHCR las imágenes que acaba de comprobar ([por qué así](docs/decisiones/0003-publicar-las-imagenes-comprobadas.md)).

## Licencia

[AGPL-3.0](LICENSE), solo la versión 3 (`AGPL-3.0-only`).
