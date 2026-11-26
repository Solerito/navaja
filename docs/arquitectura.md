# Arquitectura de Navaja

Resumen de las decisiones de diseño. Cada decisión difícil de deshacer tiene además su archivo en `docs/decisiones/`.

## Vista general

```
Navegador ──► proxy (Caddy) ──┬─► web  (Next.js)   páginas y herramientas de navegador
                              └─► api  (FastAPI)   herramientas de servidor ──► proveedor de IA (solo modo Preciso)
```

Tres contenedores (`proxy`, `web`, `api`) en `infra/compose.yaml`. En producción se entra por un túnel y ningún contenedor publica puertos en el servidor; en local solo se publica el proxy, en `127.0.0.1:8080`.

## Contenedores

Los tres comparten el mismo endurecimiento ([decisión 0002](decisiones/0002-contenedores-endurecidos-sin-salida-a-internet.md)): usuario sin privilegios, disco de solo lectura, sin capacidades, sin volcados de memoria y con tope de procesos. Lo que haya que escribir va a un tmpfs, en memoria y con tamaño fijo.

Los tres están en una red interna sin salida a internet; el proxy se une además a la red por la que se entra (la local o la del túnel). Para el modo Preciso, la API necesitará su propia red de salida (tarea 16).

| Contenedor | Memoria (sin swap) | Núcleos | En memoria |
|---|---|---|---|
| `proxy` | 128 MB | 0,5 | 1 MB para datos y 1 MB para configuración de Caddy |
| `web` | 512 MB | 1 | `/tmp`, 16 MB |
| `api` | 2 GB | 2 | `/tmp`, 16 MB; `/trabajos`, 512 MB |

El tmpfs cuenta dentro de la memoria del contenedor: con 512 MB de trabajos, a la API le quedan unos 1,5 GB para procesar. Next guarda su caché de respuestas solo en memoria, con un tope de 32 MB ([decisión 0001](decisiones/0001-cache-de-next-solo-en-memoria.md)).

Caddy sustituye los errores 5xx de la web y sus propios errores (por ejemplo, un servicio caído) por una página en español, porque la página de error 500 de Next es HTML estático en inglés. Los errores de `/api/*` pasan tal cual: son JSON y la web los interpreta.

## Herramientas como módulos

Cada herramienta es una carpeta con la misma forma:
- una ficha: id, nombre, dónde se ejecuta (navegador o servidor), qué archivos acepta y sus límites;
- sus opciones;
- una función `ejecutar(archivos, opciones) → archivo`.

Un registro lista las herramientas activas y una única página genérica (`/herramientas/[id]`) pinta siempre el mismo flujo: subir → opciones → procesar → descargar. Añadir una herramienta es crear una carpeta y apuntarla en el registro. El servidor sigue el mismo patrón en Python.

Lo esencial del contrato:
- Una herramienta nunca se llama directamente: todo pasa por `ejecutarHerramienta` (web) o `ejecutar_herramienta` (servidor), que valida el número de archivos, el tamaño (por archivo y, si la ficha lo pone, entre todos) y la cabecera `%PDF-` antes de ejecutar, y comprueba el resultado después. Las páginas las cuenta cada herramienta al leer el PDF.
- Una herramienta de navegador puede traer su propia lista de archivos elegidos (`listaArchivos`), por ejemplo con miniaturas y para ordenarlos; si no, el flujo usa la genérica. Sus dependencias pesadas se cargan solo al usarlas, para que no lleguen a todas las páginas.
- La ficha no lleva textos: el nombre, la descripción y los mensajes de error salen de `textos/es.ts`, para que la interfaz esté en un solo sitio.
- Los valores de `donde` y los códigos de error son los mismos en los dos lados, en kebab-case, para que la web pueda traducir lo que mande el servidor.

## Dónde se ejecuta cada herramienta

| Herramienta | Dónde | Motor |
|---|---|---|
| Unir y reordenar | Navegador | `@cantoo/pdf-lib` ([decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)), pdf.js para las miniaturas y dnd-kit para ordenar |
| Comprimir (3 niveles) | Servidor | Ghostscript |
| PDF a Markdown, modo Rápido | Servidor | PyMuPDF4LLM |
| PDF a Markdown, modo Preciso | Servidor y proveedor de IA externo | API gratuita de NVIDIA, página a página; Gemini como reserva |

Fase 2: dividir, extraer y rotar (navegador), marca de agua (navegador), OCR en español (servidor, OCRmyPDF), PDF a Excel/CSV (servidor, pdfplumber o Camelot), PDF a Word (servidor, pdf2docx), proteger o quitar contraseña (navegador si es viable, si no servidor).

## Unir en el navegador

Unir es la primera herramienta y no sale del equipo del usuario. Por qué `@cantoo/pdf-lib` y qué añade el motor a la biblioteca (comprobar que no falta ninguna página, rehacer los formularios, quitar metadatos y JavaScript) está en la [decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md). Cómo encajan las piezas:
- La unión corre en un Web Worker que se crea para cada unión y se termina al acabar o al cancelar: la página sigue respondiendo y la memoria se libera.
- Las miniaturas (primera página de cada archivo) las pinta pdf.js en su propio worker, servido desde la web como un archivo más, sin pedir nada a la red.
- La lista se ordena con dnd-kit: arrastrando con ratón o con el dedo, con el teclado, o con los botones subir, bajar y quitar. Los movimientos se anuncian al lector de pantalla.
- La lista con miniaturas, dnd-kit y pdf.js se descargan solo cuando hay archivos elegidos en esta herramienta; `@cantoo/pdf-lib`, solo dentro del worker al unir.
- Límites, pensados para la memoria de un móvil: de 2 a 20 archivos, 50 MB por archivo, 200 MB y 500 páginas entre todos. El resultado se llama `unido.pdf` y no lleva los metadatos de los originales.

## Trabajos en el servidor

- Subir crea un trabajo con un identificador imposible de adivinar. La web consulta el estado y descarga al terminar.
- Cola en memoria: un trabajo pesado a la vez (dos como mucho), cada uno en un proceso aparte con tiempo máximo y memoria limitada. Sin base de datos ni Redis.
- Cada trabajo vive en su carpeta dentro de `/trabajos`, un tmpfs de 512 MB (la ruta llega en `NAVAJA_CARPETA_TRABAJOS`). Se borra al descargar, a los 15 minutos como máximo, y todo al arrancar el contenedor.

## Privacidad

- Cada herramienta lleva una de estas etiquetas, según dónde se procese:
  - «Se procesa en tu navegador. El archivo no sale de tu equipo.»
  - «Se procesa en nuestro servidor. El archivo y el resultado se borran al descargarlo o, como mucho, a los 15 minutos.»
  - «Se envía a un servicio externo de IA.»
- El modo Preciso exige marcar una casilla de consentimiento.
- Los registros solo guardan herramienta, tamaño, páginas, duración y resultado.
- Sin analítica, sin cookies y sin recursos de terceros.

## Límites iniciales (configurables por variables de entorno)

| Límite | Valor |
|---|---|
| Tamaño por archivo en servidor | 50 MB |
| Páginas: comprimir / Markdown Rápido / Preciso | 300 / 300 / 30 |
| Trabajos por IP | 10 cada 10 minutos, 40 al día |
| Cupo global del modo Preciso | 300 páginas al día |
| Cola | 10 trabajos |
| Tiempo máximo por trabajo | 2 minutos (Preciso: 5) |

La memoria y los núcleos de cada contenedor están en «Contenedores».

La IP real del visitante solo se acepta de la cabecera del proxy de confianza cuando la petición llega por el túnel.

## Tecnologías

| Pieza | Elegida | Descartadas y motivo |
|---|---|---|
| Web | Next.js 16, TypeScript estricto, Tailwind 4, shadcn/ui | Vite + React; Astro (poca interactividad) |
| Calidad web | Biome, Vitest, Playwright | ESLint (TypeScript 7 choca con typescript-eslint) |
| PDF en navegador | `@cantoo/pdf-lib` ([decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)), pdf.js, dnd-kit | `pdf-lib` (abandonada, y con los PDF cifrados de propietario devuelve páginas en blanco); Ghostscript en WebAssembly (descarga grande y lento en móvil) |
| Servidor | Python 3.13, FastAPI, uv, Ruff, pytest | Node (las buenas librerías de conversión de PDF son de Python) |
| Comprimir | Ghostscript, con pikepdf para validar | Solo qpdf (apenas reduce imágenes) |
| Markdown Rápido | PyMuPDF4LLM | Docling y Marker en local (pesados y lentos sin GPU) |
| Markdown Preciso | API de NVIDIA detrás de una interfaz `ProveedorIA`; Gemini como segunda implementación | Servicios de pago |
| PDF a Word | pdf2docx | LibreOffice (convierte mal desde PDF y pesa más de 500 MB) |
| Proxy | Caddy | Nginx; repartir rutas en el túnel (distinto en local y en producción) |
| Cola | En memoria, detrás de una interfaz | Celery y Redis (de más para un solo servidor) |
| CI e imágenes | GitHub Actions y GHCR | Construir en el servidor |

## Estructura de carpetas

```
apps/web/src/app/                 inicio, /herramientas/[id], /privacidad
apps/web/src/herramientas/        contrato.ts, registro.ts y una carpeta por herramienta
apps/web/src/componentes/         tarjeta, flujo de la herramienta, zona de subida, lista de archivos, progreso, etiqueta de privacidad
apps/web/src/lib/                 formato.ts (tamaños legibles) y cliente-api.ts (crear trabajo, consultar estado, descargar)
apps/web/src/textos/es.ts         todos los textos de la interfaz
apps/web/e2e/                     pruebas con Playwright
apps/api/src/navaja_api/          main.py, config.py
apps/api/src/navaja_api/trabajos/       cola, estados, limpieza, rutas /api/trabajos
apps/api/src/navaja_api/seguridad/      validación de PDF, límites por IP, cupos
apps/api/src/navaja_api/herramientas/   contrato.py, registro.py y una carpeta por herramienta
apps/api/src/navaja_api/ia/             proveedor.py, nvidia.py, gemini.py
apps/api/tests/                   unitarias, de contrato, de integración y PDF de prueba
infra/                            Caddyfile, compose.yaml, compose.override.yaml, compose.prod.yaml, .env.example
infra/errores/                    página de error en español que sirve Caddy
docs/                             arquitectura, tareas, decisiones, guía de autoalojamiento
```

## Pruebas

- Unitarias de cada herramienta con PDF generados para el repo.
- De contrato: una batería común que toda herramienta registrada debe pasar.
- De integración del servidor: rechazos, borrado de temporales, límites y cola.
- De extremo a extremo con Playwright, en escritorio y en tamaño móvil.
- De privacidad: los registros no contienen nombres de archivo ni contenido.
- La IA externa se simula en las pruebas automáticas; la prueba con clave real es un script aparte.
