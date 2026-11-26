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
- Una herramienta nunca se llama directamente: todo pasa por `ejecutarHerramienta` (web) o `ejecutar_herramienta` (servidor), que valida el número de archivos, el tamaño y la cabecera `%PDF-` antes de ejecutar, y comprueba el resultado después.
- La ficha no lleva textos: el nombre, la descripción y los mensajes de error salen de `textos/es.ts`, para que la interfaz esté en un solo sitio.
- Los valores de `donde` y los códigos de error son los mismos en los dos lados, en kebab-case, para que la web pueda traducir lo que mande el servidor.

## Dónde se ejecuta cada herramienta

| Herramienta | Dónde | Motor |
|---|---|---|
| Unir y reordenar | Navegador | pdf-lib y pdf.js para las miniaturas |
| Comprimir (3 niveles) | Servidor | Ghostscript |
| PDF a Markdown, modo Rápido | Servidor | PyMuPDF4LLM |
| PDF a Markdown, modo Preciso | Servidor y proveedor de IA externo | API gratuita de NVIDIA, página a página; Gemini como reserva |

Fase 2: dividir, extraer y rotar (navegador), marca de agua (navegador), OCR en español (servidor, OCRmyPDF), PDF a Excel/CSV (servidor, pdfplumber o Camelot), PDF a Word (servidor, pdf2docx), proteger o quitar contraseña (navegador si es viable, si no servidor).

## Trabajos en el servidor

Un trabajo es un PDF subido que procesa una herramienta de servidor. Todo vive en la memoria de la API y en su carpeta de trabajos, sin base de datos ni Redis. Lo difícil de deshacer (proceso aparte, subida en crudo, descarga única y caducidad) está en la [decisión 0005](decisiones/0005-trabajos-en-proceso-aparte-y-descarga-unica.md). Los valores por defecto están en «Límites».

### La API

| Ruta | Qué hace |
|---|---|
| `POST /api/trabajos?herramienta=<id>` | Crea el trabajo y responde 202 con su `id` y su estado. El cuerpo es el PDF tal cual, con `Content-Type: application/pdf`; las opciones, si las hay, van como objeto JSON en la cabecera `X-Navaja-Opciones`. |
| `GET /api/trabajos/{id}` | Estado: `en-cola`, `procesando`, `terminado` o `error`, con su `donde`, su `progreso` (hoy ninguna herramienta lo da) y, si ha fallado, su `codigo`. |
| `GET /api/trabajos/{id}/resultado` | Descarga el resultado como adjunto, una sola vez. |

- Un trabajo lleva un solo archivo: las herramientas de servidor previstas (comprimir y Markdown) reciben uno. El nombre del archivo no llega al servidor; la descarga lleva el nombre que fija la herramienta.
- El id son 256 bits al azar y es la única llave del resultado. Por eso no aparece en ningún registro.
- La descarga es única: en cuanto se pide, el trabajo deja de existir para cualquier otra petición, y su carpeta se borra al acabar la respuesta, también si se corta a medias. No admite descargas por trozos (`Range`), que gastarían la única descarga.
- Todas las respuestas llevan `Cache-Control: no-store`, y la descarga, `X-Content-Type-Options: nosniff`.
- La web habla con estas rutas desde `apps/web/src/lib/cliente-api.ts`, que no acepta ningún estado, `donde` o código que no conozca. Aún no está conectado a la página de herramienta: llega con la primera herramienta de servidor (tareas 10 y 11).

Los errores son siempre `{"codigo": "..."}` en kebab-case, nunca rutas, nombres ni mensajes de excepciones:

| Código | Estado HTTP | Cuándo |
|---|---|---|
| `herramienta-no-encontrada` | 404 | La herramienta no está publicada. |
| `tipo-no-admitido` | 415 | El cuerpo no es `application/pdf`. Exigirlo obliga además a la comprobación previa de CORS desde otra web. |
| `opciones-no-validas` | 400, o en el estado | La cabecera de opciones no es un objeto JSON corto. Si lo es pero no vale para la herramienta, el trabajo acaba en `error` con este código. |
| `sin-archivos` | 400 | El cuerpo está vacío. |
| `demasiado-grande` | 413 | El cuerpo pasa del tope (el menor entre el del servidor y el de la herramienta). Se corta en cuanto lo pasa, sin leer el resto. |
| `subida-lenta` | 408 | La subida no termina dentro de su tiempo máximo. |
| `cola-llena` | 503 | No queda hueco en la cola, en el presupuesto de bytes o en la carpeta de trabajos. |
| `trabajo-no-encontrado` | 404 | El trabajo no existe, ya se descargó o ya se borró. |
| `trabajo-no-terminado` | 409 | Se pide el resultado antes de que el trabajo termine. |
| `tiempo-agotado` | en el estado | El trabajo pasó de su tiempo máximo y se mató. |
| `ruta-no-encontrada`, `metodo-no-admitido` | 404, 405 | Ruta o método que no existen bajo `/api`. |
| `desconocido` | 500, o en el estado | Cualquier otro fallo. |

Los demás códigos de la herramienta (`no-es-pdf`, `demasiados-archivos`…) llegan en el estado de un trabajo con `error`.

### El proceso de cada trabajo

- La cola admite un número fijo de trabajos sin terminar (las subidas en curso cuentan) y ejecuta uno a la vez, dos como mucho: cada uno es un proceso con su propia memoria.
- Cada trabajo arranca un proceso de Python nuevo, que no hereda la memoria del servidor, donde están los trozos de las demás subidas en curso. Antes de tocar el PDF, el proceso:
  - crea su propio grupo de procesos, para que al matarlo caigan también los programas que lance;
  - manda su salida a `/dev/null`, porque una traza podría llevar rutas o trozos del contenido;
  - se pone límites de memoria, de tamaño de archivo y de CPU, y se ofrece el primero al OOM killer: si falta memoria, que caiga un trabajo antes que el servidor;
  - se marca como no volcable, para que otro proceso con el mismo usuario no lea su memoria;
  - vacía su entorno (salvo `PATH` y `LANG`) y lleva temporales, caché y directorio de trabajo a su carpeta.
- Devuelve el resultado por una tubería en JSON, nunca en pickle, y el servidor lo vuelve a comprobar como si viniera de un desconocido: que el archivo esté dentro de la carpeta del trabajo, con un tipo MIME permitido y un nombre válido.
- Al pasar del tiempo máximo se mata el grupo entero y el trabajo acaba con `tiempo-agotado`. Al terminar bien también se mata el grupo, para que no quede vivo ningún programa lanzado.
- Los límites solo se aplican en Linux. Lo que aún falta es aislar los trabajos entre sí: todos corren con el mismo usuario. Landlock y que los nietos no escapen del grupo son requisito previo de la tarea 10 (en `docs/tareas.md`).

### Temporales y borrado

- Cada trabajo tiene una carpeta, con su id como nombre y permisos 0700, dentro de `NAVAJA_CARPETA_TRABAJOS` (en el contenedor, el tmpfs `/trabajos`). Esa carpeta base debe ser del usuario de la API y tener permisos 0700, o la API no arranca: fuera del contenedor está por defecto en el temporal del sistema, con un nombre predecible que otro usuario podría ocupar antes.
- La subida se escribe por trozos directamente en la carpeta del trabajo, con un nombre fijo. Nada pasa por `/tmp`.
- Un presupuesto de bytes evita que se llene la carpeta de trabajos: cada subida aparta su tope al empezar, se ajusta a lo recibido y después al tamaño del resultado. Lo que escribe un trabajo mientras se procesa aún no cuenta (apuntado para la tarea 10).
- Se borra:
  - al descargar el resultado, en cuanto acaba la respuesta;
  - en cuanto un trabajo falla o una subida se rechaza o se corta (el trabajo con `error` se queda en memoria, sin archivos, para que la web vea su código);
  - la entrada, en cuanto el trabajo termina bien: solo queda el resultado;
  - por caducidad, contada desde la subida y no desde el final, esté el trabajo como esté (si se está procesando, se mata). La limpieza pasa cada 30 segundos, y la API no arranca si la caducidad más ese intervalo pasan de 15 minutos;
  - todo, al arrancar y al apagar la API. Solo se borran entradas con forma de id, por si la variable apuntara por error a otra carpeta.

### Qué se registra

- Una línea por cada trabajo terminado y por cada subida rechazada por tamaño, tiempo o cola llena: herramienta, tamaño, páginas, duración y resultado. Las páginas salen como `-` hasta que se cuenten (tarea 11).
- Nunca el id del trabajo, el nombre del archivo, su contenido ni las opciones.
- Una excepción sin controlar se registra con un mensaje fijo, sin su texto ni su traza, que podrían llevar la ruta del trabajo y con ella su id.
- La imagen arranca uvicorn sin registro de acceso, porque la ruta lleva el id. Caddy no tiene registro de acceso y solo escribe errores.
- La CI hace un trabajo de punta a punta a través del proxy y comprueba que los registros de la API y del proxy no contienen el id, el nombre ni el contenido.

### Delante, Caddy

- Corta en 51 MiB el cuerpo de `/api/*`, por si fallara el tope de 50 MiB de la API.
- No tiene tiempos máximos de lectura ni de escritura: en Go cuentan desde el principio de la petición y cortarían una descarga lenta, gastando la única descarga. La subida lenta ya la corta la API.

La herramienta de ejemplo de servidor, que solo copia el PDF, se publica únicamente con `NAVAJA_HERRAMIENTA_EJEMPLO=1`: en `compose.override.yaml` (local y CI) y en las pruebas. En producción no existe.

## Privacidad

- Cada herramienta lleva una de estas etiquetas, según dónde se procese:
  - «Se procesa en tu navegador. El archivo no sale de tu equipo.»
  - «Se procesa en nuestro servidor. El archivo y el resultado se borran al descargarlo o, como mucho, a los 15 minutos.»
  - «Se envía a un servicio externo de IA.»
- El modo Preciso exige marcar una casilla de consentimiento.
- Los registros solo guardan herramienta, tamaño, páginas, duración y resultado.
- Sin analítica, sin cookies y sin recursos de terceros.

## Límites

Los de la API se leen de variables de entorno al arrancar (`apps/api/src/navaja_api/config.py`). Un valor mal escrito o fuera de rango para el arranque: es mejor no levantar la API que levantarla con otro límite. Los que no tienen variable aún no están programados.

| Límite | Valor por defecto | Variable |
|---|---|---|
| Tamaño de la subida (un archivo por trabajo) | 50 MiB | `NAVAJA_TAMANO_MAXIMO_MB` |
| Tiempo para recibir la subida | 2 minutos | `NAVAJA_TIEMPO_SUBIDA_S` |
| Cola (trabajos sin terminar, subidas en curso incluidas) | 10 | `NAVAJA_CAPACIDAD_COLA` |
| Trabajos procesándose a la vez | 1 (2 como mucho) | `NAVAJA_TRABAJOS_SIMULTANEOS` |
| Tiempo máximo por trabajo | 2 minutos (Preciso: 5, aún sin programar) | `NAVAJA_TIEMPO_MAXIMO_S` |
| Memoria virtual del proceso de cada trabajo (solo Linux) | 768 MiB | `NAVAJA_MEMORIA_TRABAJO_MB` |
| Tamaño de cada archivo que escribe un trabajo (solo Linux) | 100 MiB | fijo |
| Bytes de todos los trabajos a la vez | 448 MiB, de un tmpfs de 512 MB | `NAVAJA_PRESUPUESTO_TRABAJOS_MB` |
| Caducidad desde la subida | 870 s; con la limpieza cada 30 s, todo se borra como mucho a los 15 minutos | `NAVAJA_CADUCIDAD_S` |
| Páginas: comprimir / Markdown Rápido / Preciso | 300 / 300 / 30 | — (tarea 11 y siguientes) |
| Trabajos por IP | 10 cada 10 minutos, 40 al día | — (tarea 18) |
| Cupo global del modo Preciso | 300 páginas al día | — (tarea 17) |

La carpeta de los trabajos llega en `NAVAJA_CARPETA_TRABAJOS`. La memoria y los núcleos de cada contenedor están en «Contenedores».

La IP real del visitante solo se acepta de la cabecera del proxy de confianza cuando la petición llega por el túnel.

## Tecnologías

| Pieza | Elegida | Descartadas y motivo |
|---|---|---|
| Web | Next.js 16, TypeScript estricto, Tailwind 4, shadcn/ui | Vite + React; Astro (poca interactividad) |
| Calidad web | Biome, Vitest, Playwright | ESLint (TypeScript 7 choca con typescript-eslint) |
| PDF en navegador | pdf-lib (o `@cantoo/pdf-lib`, se decide con una prueba), pdf.js, dnd-kit | Ghostscript en WebAssembly (descarga grande y lento en móvil) |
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
apps/api/src/navaja_api/trabajos/       rutas /api/trabajos, subida, gestor, cola, proceso del trabajo, estados, limpieza, bitácora
apps/api/src/navaja_api/seguridad/      validación de PDF, errores sin datos, endurecimiento del proceso; límites por IP y cupos (tarea 18)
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
