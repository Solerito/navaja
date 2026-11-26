# Tareas

Una rama y un pull request por tarea (`tarea/NN-nombre`). Las horas son una estimación de trabajo equivalente de una persona. El diseño está en `docs/arquitectura.md`.

Estados: pendiente, en curso, en revisión (pull request abierto), fusionada.

## Fase 0: cimientos

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 01 | Skills aprobadas, subagentes, `CLAUDE.md`, documentación inicial | 2 | fusionada |
| 02 | Estructura del repo, Biome, Ruff, Vitest, pytest, licencia AGPL | 3 | fusionada |
| 03 | Contrato y registro de herramientas en web y servidor, con una herramienta de ejemplo que pasa las pruebas de contrato | 4 | fusionada |
| 04 | Interfaz base: inicio con tarjetas, página genérica de herramienta, zona de subida, etiquetas de privacidad, textos en `es.ts`, móvil primero | 5 | fusionada |
| 05 | Docker: Dockerfiles, compose con Caddy, comprobaciones de salud, usuario sin privilegios | 3 | en revisión |
| 06 | CI en GitHub Actions: lint, tipos, pruebas y construcción de imágenes | 2 | en revisión |

Se cierra cuando: `docker compose up` levanta los tres contenedores sanos, la web carga en local, la herramienta de ejemplo pasa las pruebas de contrato y la CI sale en verde.

## Fase 1a: unir PDF

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 07 | Unir en el navegador dentro de un worker, con miniaturas y reordenar arrastrando (también táctil) | 7 | en revisión |
| 08 | Errores claros (PDF protegido, archivo roto, demasiado grande para el móvil) y pruebas | 4 | en revisión |

## Fase 1b: comprimir

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 09 | Sistema de trabajos: cola, estados, temporales en memoria, borrado automático, rutas de la API | 6 | pendiente |
| 10 | Compresión con Ghostscript en tres niveles; si el resultado pesa más, se devuelve el original y se avisa | 4 | pendiente |
| 11 | Validación de entrada (PDF de verdad, páginas, protegido) y pruebas de integración | 3 | pendiente |

## Fase 1c: PDF a Markdown, modo Rápido

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 12 | Conversión con PyMuPDF4LLM: títulos, listas, tablas sencillas e imágenes | 6 | pendiente |
| 13 | Salida para Obsidian: `.md` o `.zip` con imágenes, enlaces `![[imagen]]` o estándar, vista previa y copiar | 5 | pendiente |
| 14 | Pruebas con PDF de referencia y aviso cuando el PDF es escaneado | 4 | pendiente |

## Fase 1d: PDF a Markdown, modo Preciso

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 15 | Prueba corta con clave real: comparar modelos sobre 5 PDF y elegir | 3 | pendiente |
| 16 | Interfaz `ProveedorIA` con NVIDIA y Gemini, envío página a página, limpieza de la respuesta | 6 | pendiente |
| 17 | Consentimiento, cupo diario, progreso por páginas y pruebas con proveedor simulado | 4 | pendiente |

## Fase 1e: endurecer y publicar

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 18 | Límites por IP y cupos, cabeceras de seguridad, auditoría de seguridad y privacidad | 5 | pendiente |
| 19 | Pruebas de extremo a extremo de los tres flujos y revisión de accesibilidad | 4 | pendiente |
| 20 | README de portfolio, guía de autoalojamiento y decisiones documentadas | 3 | pendiente |
| 21 | Despliegue, monitorización y prueba real desde el móvil | 3 | pendiente |

Antes de publicar: informe del guardián sin hallazgos graves; un `.exe` renombrado a `.pdf` se rechaza; el trabajo número 11 en 10 minutos se rechaza; los registros no contienen nombres de archivo.

## Fase 2

| Herramienta | Dónde | Motor | Horas |
|---|---|---|---|
| Dividir, extraer y rotar | Navegador | pdf-lib | 8 a 10 |
| Marca de agua | Navegador | pdf-lib | 6 |
| OCR en español | Servidor | OCRmyPDF + Tesseract | 12 a 14 |
| PDF a Excel/CSV | Servidor | pdfplumber o Camelot | 14 a 18 |
| PDF a Word | Servidor | pdf2docx | 10 a 12 |
| Proteger o quitar contraseña | Navegador si es viable, si no servidor | qpdf / pikepdf | 8 a 10 |

## Abierto

Decisión pendiente de Unai:
- Cambiar `httpx` por `httpx2` en las dependencias de desarrollo de la API. El cliente de pruebas de Starlette avisa de que `httpx` está obsoleto; `httpx2` es su sucesor oficial.
- Declarar o no `pydantic` como dependencia directa en `apps/api/pyproject.toml`. El código la usa directamente, pero hoy solo llega a través de FastAPI.

Sin tarea asignada:
- El 404 de un id desconocido es la página de error vacía de Next (`__next_error__`). Sin JavaScript sale en blanco y sin `<title>`.
- Cuando exista `/privacidad`, la etiqueta de privacidad debe enlazar a esa página.
- Una URL con `%` mal formado (`/herramientas/%ZZ`) da 500 en Next en vez de 400 o 404. Detrás de Caddy sale la página de error con el 500.
- Si algún día hay acciones de servidor, la sustitución de los 5xx de la web en Caddy debe limitarse a respuestas `Content-Type: text/html`.
- Opcional: borrar npm, npx y corepack de la imagen final de la web, que no los usa.
- Mientras sale «Procesando…» no hay botón de cancelar. El flujo ya acepta una señal de cancelación (unir termina su worker al recibirla), pero la interfaz no la ofrece.
- Las miniaturas de PDF escaneados con imágenes JPX o JBIG2 pueden salir vacías, y algún texto con fuentes no incrustadas, con otra fuente: pdf.js va sin los descodificadores wasm ni los datos de fuentes, para no pedir nada a la red (ver la [decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)). La unión no se ve afectada.
- Turbopack copia también el `.ts` original de los workers (`worker.ts` y `pdf-worker.ts` de unir) a `/_next/static/media`. Es código del repo, que es público, así que no expone nada, pero son archivos que se sirven sin necesidad.
- `pdfjs-dist` trae como dependencia opcional `@napi-rs/canvas`, un binario nativo que `npm ci` descarga en la fase de construcción. No se usa en el navegador ni acaba en la imagen.

Para cerrar la fase 0 (los contenedores aún no se han construido ni levantado: en el equipo de desarrollo no hay Docker):
- Que los tres contenedores arranquen sanos; la web cargue en http://127.0.0.1:8080; el Caddyfile sea válido; con `web` o `api` parados salga la página de error en español (con GET, HEAD y POST); una ruta de más de 512 caracteres dé 414, y `/_next/image` dé 404. Ahora lo comprueba la CI en cada pull request (job Contenedores) con `.github/scripts/comprobar-contenedores.sh`. En una máquina con Docker se puede lanzar el mismo script tras `docker compose up --build --wait` desde `infra/`.

Para después de la tarea 06 (CI):
- Todo lo de Docker y GHCR se comprobará por primera vez cuando corra la CI: la construcción de las imágenes, el script de los contenedores y la publicación en GHCR (el primer push a `main`).
- Visibilidad de los paquetes de GHCR. Nacen privados. Recomendación: hacerlos públicos tras la primera publicación, para que el servidor descargue las imágenes sin guardar ningún secreto.
- Reglas de la rama `main` en GitHub: exigir pull request y que pasen los checks Web, API y Contenedores; bloquear el push forzado; y activar «Require approval for all external contributors» para que la CI no corra sin permiso con pull requests de desconocidos.
- Decidir si se añaden npm y uv a Dependabot. Hoy solo vigila las imágenes base, la imagen de Caddy y las acciones. Desde la tarea 07 pesa más: `@cantoo/pdf-lib` pide `culori`, `node-html-better-parser` y `tslib` con rangos abiertos (`>=`), así que sus versiones solo las fija `package-lock.json` y nadie avisa si sale un arreglo de seguridad.
- Solo se publica la imagen amd64. Si el servidor fuera ARM, habría que construir también esa arquitectura.
- Confirmar la licencia de las imágenes: la etiqueta OCI dice `AGPL-3.0-only`. Si se prefiere `AGPL-3.0-or-later`, hay que cambiarla en los dos Dockerfile (las pruebas aceptan las dos).

Para cerrar la tarea 07 (a mano, en un navegador real; las pruebas automáticas corren en Node y happy-dom, sin worker ni canvas de verdad):
- Que la unión corra en el worker y la página siga respondiendo mientras tanto, y que las miniaturas se pinten sin ninguna petición a otro dominio (pestaña de red).
- Reordenar arrastrando con ratón y con el dedo en un móvil, y con el teclado y los botones subir, bajar y quitar.
- Con un lector de pantalla real: las instrucciones del asa y los anuncios al coger, mover, soltar y cancelar.
- La lista con miniaturas a 360 px de ancho.

Para cerrar la tarea 08 (a mano, en un navegador real; las pruebas corren en Node y happy-dom):
- Errores de memoria de verdad en Chrome, Safari y Firefox, con archivos grandes en un móvil: que salga «sin memoria» y no «algo ha fallado», también cuando muere el worker.
- El aviso de memoria en móviles reales: `navigator.deviceMemory` en Chrome para Android y `pointer: coarse` en Safari y Firefox de móvil.
- Que un PDF cifrado con AES-256 (solo de propietario) se una en el navegador. En Node, pdf-lib calcula la clave (algoritmo 2.B) con el `crypto` de Node; en el navegador va por su propio código JavaScript, que las pruebas no recorren.
- Con un lector de pantalla real: que lea el mensaje de error con el nombre del archivo, y el aviso de memoria al aparecer.

Para la tarea 09 (sistema de trabajos):
- Los registros de acceso de uvicorn escriben la ruta y la consulta completas. En la imagen ya van desactivados (`--no-access-log`); el servidor de desarrollo los sigue escribiendo. Si se sustituyen por un registro propio, solo con lo permitido.
- Leer la carpeta de los trabajos de `NAVAJA_CARPETA_TRABAJOS`. El nombre ya está fijado en `infra/compose.yaml` (un tmpfs `/trabajos` de 512 MB), pero el código aún no lo lee.
- Starlette guarda en `/tmp` las subidas de más de 1 MB cuando se usa `UploadFile` o `request.form()`, y en el contenedor `/tmp` es un tmpfs de 16 MB. La subida debe escribirse directamente en la carpeta del trabajo (o con `TMPDIR` dentro de `/trabajos`).
- Como defensa extra, `request_body { max_size ... }` en el `handle /api/*` de Caddy.
- Validar las opciones desde un `dict` dentro de `ejecutar_herramienta`, sin registrar el `ValidationError`, que incluye los valores recibidos.
- Guardar las entradas en la carpeta del trabajo con nombres generados por el servidor.
- Poner `TMPDIR` en la carpeta del trabajo dentro del proceso aparte, para que ningún temporal acabe fuera de ella.
- Cortar el tamaño durante la subida, no al terminarla, y poner un tope total por trabajo.
- Borrar la carpeta del trabajo en cuanto falle, sin esperar a los 15 minutos.
- Servir las descargas con `Content-Disposition: attachment` y `X-Content-Type-Options: nosniff`.
- En la web, traducir el `donde` y los códigos de error que mande el servidor sin aceptar valores desconocidos.
- No exponer ninguna herramienta real antes de que se cuenten las páginas (tarea 11). Hoy el servidor valida el número de archivos, el tamaño y la cabecera `%PDF-`, pero no las páginas: llegan con pikepdf (tarea 11). En la web ya las cuenta unir en su motor (tarea 07).

Para la tarea 16 (proveedor de IA):
- La red `interna` tiene `internal: true`: hoy ningún contenedor sale a internet. El modo Preciso necesitará una red de salida solo para `api`, sin quitar `internal` a la interna.

Para la tarea 17 (consentimiento del modo Preciso):
- La etiqueta de IA debe decir qué se envía y a quién, cuando se sepa.

Para la tarea 18 (límites y cabeceras de seguridad):
- La CSP debe incluir `connect-src 'self'` y `form-action 'self'`.
- Por la herramienta de unir (tarea 07): `img-src 'self' blob:` para las miniaturas; `worker-src 'self'`, comprobando que basta con los workers de Turbopack (cargan sus trozos con `importScripts` desde `/_next/static`), y `script-src` sin `'unsafe-eval'` (pdf.js 6 ya no usa `eval`).
- Next guarda en un `Map` sin límite (`SharedCacheControls`) una entrada por cada ruta distinta: unos 0,6 KB con rutas cortas, más con rutas largas (Caddy corta en 512 caracteres). Con muchísimas URL inventadas bajo `/herramientas/*`, la web puede agotar sus 512 MB y reiniciarse. Opciones: rechazar los ids que no están en el registro antes de que Next pinte (un `src/proxy.ts` que reescriba a una ruta fija, que además arregla el 404 en blanco apuntado arriba) y límites por IP también para la web.
- Caddy pasa `CF-Connecting-IP` y `X-Real-IP` tal como llegan. Hace falta una red propia para el conector del túnel y el proxy, `trusted_proxies` con el conector y `client_ip_headers CF-Connecting-IP`. En uvicorn, nunca `--forwarded-allow-ips '*'`.

Para la tarea 19 (extremo a extremo y accesibilidad):
- Revisar la interfaz a 360 px y con un lector de pantalla real.
- Comprobar en una navegación real con `<Link>` que el flujo vuelve a cero al ocultarse con `<Activity>`.
- «Procesando…» puede leerse dos veces: recibe el foco y también lo anuncia la región de estado.

Para la tarea 21 (despliegue):
- Comprobar que `docker info` no avisa de que falta el límite de swap y que `memory.swap.max` del contenedor de la API vale 0. Si el kernel no cuenta la swap, Docker ignora `memswap_limit` y el tmpfs de los trabajos podría acabar en la swap.
- `docker.service` hereda `LimitCORE=infinity`; por eso compose pone `ulimits core: 0`. Comprobar que dentro de los contenedores `ulimit -c` da 0.

Skills:
- `playwright-best-practices` y `vitest` pasaron las auditorías pero no se leyeron enteras; no están instaladas. Se pueden revisar al llegar a las pruebas.
