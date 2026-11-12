# Tareas

Una rama y un pull request por tarea (`tarea/NN-nombre`). Las horas son una estimación de trabajo equivalente de una persona. El diseño está en `docs/arquitectura.md`.

Estados: pendiente, en curso, en revisión (pull request abierto), fusionada.

## Fase 0: cimientos

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 01 | Skills aprobadas, subagentes, `CLAUDE.md`, documentación inicial | 2 | fusionada |
| 02 | Estructura del repo, Biome, Ruff, Vitest, pytest, licencia AGPL | 3 | fusionada |
| 03 | Contrato y registro de herramientas en web y servidor, con una herramienta de ejemplo que pasa las pruebas de contrato | 4 | fusionada |
| 04 | Interfaz base: inicio con tarjetas, página genérica de herramienta, zona de subida, etiquetas de privacidad, textos en `es.ts`, móvil primero | 5 | en revisión |
| 05 | Docker: Dockerfiles, compose con Caddy, comprobaciones de salud, usuario sin privilegios | 3 | pendiente |
| 06 | CI en GitHub Actions: lint, tipos, pruebas y construcción de imágenes | 2 | pendiente |

Se cierra cuando: `docker compose up` levanta los tres contenedores sanos, la web carga en local, la herramienta de ejemplo pasa las pruebas de contrato y la CI sale en verde.

## Fase 1a: unir PDF

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 07 | Unir en el navegador dentro de un worker, con miniaturas y reordenar arrastrando (también táctil) | 7 | pendiente |
| 08 | Errores claros (PDF protegido, archivo roto, demasiado grande para el móvil) y pruebas | 4 | pendiente |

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

Para la tarea 05 (Docker):
- Cada URL inventada bajo `/herramientas/*` hace que Next escriba unos 5 archivos en `.next/server/route-cache`, sin límite. Puede llenar el disco. Hay que decidir cómo se limita y qué hace Next con un sistema de archivos de solo lectura. Una opción sin documentar, `experimental.isrFlushToDisk: false`, deja esa caché solo en memoria, con el límite de `cacheMaxMemorySize`.
- En el equipo de desarrollo no hay Docker instalado (sí WSL). Hace falta para comprobar los contenedores en local.
- Página de error en español en Caddy: el HTML estático del error 500 que genera Next sale en inglés y no se puede sustituir.
- `output: "standalone"` en la configuración de Next y un `.dockerignore` por aplicación.
- `NEXT_TELEMETRY_DISABLED=1` en la imagen y en la CI.
- La misma serie de uv en la imagen que en local.

Para las tareas 07 y 09 (primeras herramientas):
- `FlujoHerramienta` importa el registro en el navegador. Cada herramienta debe cargar sus dependencias pesadas con `await import(...)` dentro de `ejecutar`, para que no lleguen a todas las páginas.

Para la tarea 09 (sistema de trabajos):
- Los registros de acceso de uvicorn escriben la ruta y la consulta completas. Hay que desactivarlos o sustituirlos antes de que haya herramientas.
- Validar las opciones desde un `dict` dentro de `ejecutar_herramienta`, sin registrar el `ValidationError`, que incluye los valores recibidos.
- Guardar las entradas en la carpeta del trabajo con nombres generados por el servidor.
- Poner `TMPDIR` en la carpeta del trabajo dentro del proceso aparte, para que ningún temporal acabe fuera de ella.
- Cortar el tamaño durante la subida, no al terminarla, y poner un tope total por trabajo.
- Borrar la carpeta del trabajo en cuanto falle, sin esperar a los 15 minutos.
- Servir las descargas con `Content-Disposition: attachment` y `X-Content-Type-Options: nosniff`.
- En la web, traducir el `donde` y los códigos de error que mande el servidor sin aceptar valores desconocidos.
- No exponer ninguna herramienta real antes de que se cuenten las páginas (tarea 11). Hoy se validan el número de archivos, el tamaño y la cabecera `%PDF-`, pero no las páginas: llegan con pdf-lib en la web (tareas 07 y 08) y con pikepdf en el servidor (tarea 11).

Para la tarea 17 (consentimiento del modo Preciso):
- La etiqueta de IA debe decir qué se envía y a quién, cuando se sepa.

Para la tarea 18 (cabeceras de seguridad):
- La CSP debe incluir `connect-src 'self'` y `form-action 'self'`.

Para la tarea 19 (extremo a extremo y accesibilidad):
- Revisar la interfaz a 360 px y con un lector de pantalla real.
- Comprobar en una navegación real con `<Link>` que el flujo vuelve a cero al ocultarse con `<Activity>`.
- «Procesando…» puede leerse dos veces: recibe el foco y también lo anuncia la región de estado.

Skills:
- `playwright-best-practices` y `vitest` pasaron las auditorías pero no se leyeron enteras; no están instaladas. Se pueden revisar al llegar a las pruebas.
