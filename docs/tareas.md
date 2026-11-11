# Tareas

Una rama y un pull request por tarea (`tarea/NN-nombre`). Las horas son una estimación de trabajo equivalente de una persona. El diseño está en `docs/arquitectura.md`.

Estados: pendiente, en curso, en revisión (pull request abierto), fusionada.

## Fase 0: cimientos

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 01 | Skills aprobadas, subagentes, `CLAUDE.md`, documentación inicial | 2 | en revisión |
| 02 | Estructura del repo, Biome, Ruff, Vitest, pytest, licencia AGPL | 3 | pendiente |
| 03 | Contrato y registro de herramientas en web y servidor, con una herramienta de ejemplo que pasa las pruebas de contrato | 4 | pendiente |
| 04 | Interfaz base: inicio con tarjetas, página genérica de herramienta, zona de subida, etiquetas de privacidad, textos en `es.ts`, móvil primero | 5 | pendiente |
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

- En el equipo de desarrollo no hay Docker instalado (sí WSL). Hace falta para comprobar la tarea 05 en local.
- Las skills `playwright-best-practices` y `vitest` pasaron las auditorías pero no se leyeron enteras; no están instaladas. Se pueden revisar al llegar a las pruebas.
