# Navaja

Caja de herramientas de PDF: web pública, en español y sin cuentas. Se sube un PDF, se elige una herramienta y se descarga el resultado. Proyecto personal y de portfolio, autoalojado, con licencia AGPL-3.0.

El diseño y sus motivos están en `docs/arquitectura.md`; las tareas, en `docs/tareas.md`.

## Arquitectura en corto
- `apps/web`: Next.js + TypeScript. Páginas y herramientas que se ejecutan en el navegador.
- `apps/api`: FastAPI (Python). Herramientas de servidor, cola de trabajos en memoria y temporales en RAM.
- `infra/`: Caddy delante de los dos, `compose.yaml`. En producción solo se entra por el túnel; ningún contenedor publica puertos.
- Cada herramienta es una carpeta que cumple un contrato común y se apunta en un registro. Añadir o quitar una no toca las demás.

## Reglas de trabajo
- Ramas: una por tarea, `tarea/NN-nombre`. El coordinador (la sesión principal de Claude) hace los commits, sube la rama, abre el pull request contra `main` y, con todos los checks de la CI en verde, lo fusiona (`gh pr merge --merge`) y borra la rama en GitHub. También atiende y fusiona los de Dependabot. Los subagentes no hacen commit ni push.
- `main` solo cambia fusionando un pull request. Nunca se hace push directo a `main` ni push forzado: una rama ya subida que choca con `main` se pone al día con un merge de `main`, no con rebase.
- Al terminar cada tarea (fusionada), el coordinador para y no empieza la siguiente: Unai limpia la conversación entre tareas.
- Cada pull request explica qué se ha hecho, cómo probarlo a mano y qué queda abierto.
- Una dependencia que no esté en el plan no se añade sin preguntarle a Unai.
- Nada que toque el homelab o secretos sin que Unai lo lance o lo apruebe.
- Interfaz solo en español; todos los textos visibles en `apps/web/src/textos/es.ts`.
- Nombres de dominio en español, como en el plan (`herramientas`, `trabajos`, `contrato`, `registro`).
- Pruebas en lo importante: cada herramienta, el contrato, los límites y la privacidad.

## Privacidad (es la promesa del proyecto)
- Lo que se pueda procesar en el navegador no sale del equipo del usuario.
- El servidor no registra nombres de archivo ni contenido. Solo: herramienta, tamaño, páginas, duración y resultado.
- Los temporales viven en la carpeta del trabajo, en memoria, y se borran al descargar, al cancelar, a los 15 minutos y al arrancar.
- La web no carga nada de terceros. El servidor solo llama al proveedor de IA en el modo Preciso y con consentimiento.
- La interfaz dice exactamente lo que hace el código.

## Datos públicos
En el README, la web y cualquier archivo del repo no aparecen datos personales de Unai, ni IPs, puertos o nombres del homelab.

## Skills de la comunidad
Están en `.claude/skills/` y se instalaron tras leer todos sus archivos y consultar las auditorías de skills.sh. Antes de instalar otra, se repite esa revisión completa: fuente y auditorías, lectura de todos los archivos sin ejecutar nada, y descarte ante cualquier señal rara. `skills-lock.json` guarda de dónde viene cada una.

## Subagentes
En `.claude/agents/`: `implementador`, `revisor`, `probador`, `guardian` y `documentador`. Flujo de cada tarea: implementador → revisor y probador en paralelo (y guardián si toca servidor, Docker o datos) → correcciones (dos rondas como máximo) → documentador → comprobación completa, commit, push de la rama y pull request → con la CI en verde, el coordinador lo fusiona y borra la rama → parar hasta la siguiente tarea.

Modelos, en el frontmatter de cada agente: `implementador`, `revisor` y `probador` en Sonnet con `effort: high`; `documentador` en Haiku con `effort: medium`; `guardian` sin `model`, con el de la sesión principal, porque vigila la seguridad y la privacidad. No se baja el revisor ni el probador a Haiku: son el filtro de calidad, y un fallo que se les escape cuesta otra ronda de correcciones.

## Comandos
Web, desde `apps/web` (Node 24 o superior):
- `npm ci`: instalar dependencias.
- `npm run dev`: servidor de desarrollo.
- `npm run verificar`: comprobación completa (lint, tipos, build y pruebas, en ese orden). Es la que hay que pasar antes de un commit.
- Por separado: `npm run lint`, `npm run format` (arregla formato e imports), `npm run typecheck`, `npm test`, `npm run build`, `npm run start`.
- Con `output: "standalone"`, `npm run start` avisa de que no es el modo previsto. La imagen arranca `node server.js` desde `.next/standalone`, con `.next/static` y `public` copiadas al lado.

API, desde `apps/api` (Python 3.13 con uv):
- `uv sync`: instalar dependencias.
- `uv run uvicorn navaja_api.main:app --reload`: servidor de desarrollo.
- `uv run ruff check .`, `uv run ruff format --check .` y `uv run pytest`: comprobación completa. En Linux, las pruebas necesitan Landlock ABI 6 (kernel 6.12 o posterior).

Docker, desde `infra/` (en el equipo de desarrollo no hay Docker; lo comprueba la CI):
- `docker compose up --build`: local. Construye las dos imágenes desde el repo (Compose añade `compose.override.yaml`) y publica solo el proxy, en http://127.0.0.1:8080.
- `bash ../.github/scripts/comprobar-contenedores.sh`: tras `docker compose up --build --wait`, comprueba los contenedores a través del proxy (salud, la CSP de la web, un trabajo de punta a punta, otro de `comprimir` y otro de `pdf-a-markdown` con enlaces de Obsidian y registros sin su id, su contenido ni su carpeta de imágenes, 414, 502 con la web o la API paradas). Deja `web` y `api` parados; luego, `docker compose down`.
- `docker compose -f compose.yaml -f compose.prod.yaml up -d`: producción, con las imágenes de GHCR y sin puertos publicados. Necesita `infra/.env`, copiado de `.env.example` (`NAVAJA_ETIQUETA` y `NAVAJA_RED_TUNEL`).

CI, en `.github/workflows/ci.yml`: `Web` (`npm run verificar`) y `API` (ruff y pytest) siempre; `Contenedores` (compose y el script de arriba) solo en pull requests; `Publicar imágenes` solo con push a `main`: repite lo de Contenedores y sube a GHCR esas mismas imágenes con la etiqueta `sha-` y 7 caracteres del commit.

## Convenciones de este repo
- La prueba `src/privacidad/sin-terceros.test.ts` revisa el HTML y el CSS del build y falla si cargan algo de otro dominio. Sin build se salta en local y falla si la variable `CI` está definida; por eso se usa `npm run verificar`.
- La documentación automática de FastAPI (`/docs`, `/redoc`, `/openapi.json`) está desactivada a propósito: carga recursos de terceros. No se reactiva.
- Hay un solo `.gitignore`, el de la raíz. Biome lo lee con `vcs.root` en `apps/web/biome.json`.
- En `apps/web/src/textos/es.ts`, cada texto es una cadena o una función que devuelve una cadena (para textos con parámetros).
- Finales de línea LF en todo el repo (`.gitattributes`).
- Las herramientas solo se ejecutan con `ejecutarHerramienta` / `ejecutar_herramienta`. En la web, `ejecutarHerramienta` acepta cualquier herramienta y pasa las de servidor a `ejecutarEnServidor` (`lib/cliente-api.ts`), que carga con `import()`. Una herramienta con opciones exporta su componente en `Opciones` (como `comprimir/selector-nivel.tsx`). Los códigos de error, de `donde` y de los avisos van en kebab-case y con los mismos literales en los dos lados.
- Una herramienta nueva necesita su entrada en `textos.herramientas`; sin ella no compila.
- El registro llega al navegador y a la página de servidor: las dependencias pesadas de una herramienta solo se alcanzan con `await import()` dentro de `ejecutar` o desde un worker (unir: `@cantoo/pdf-lib` solo la importa el motor, que carga `worker.ts`), nunca desde lo que importa `index.ts`.
- Una lista propia (`listaArchivos`) se envuelve con `lazy()` en un módulo frontera con `"use client"` (como `unir/lista.ts`). Si el `import()` queda a la vista de la página de servidor, Turbopack mete el componente y sus dependencias en todas las páginas.
- La vista del resultado de una herramienta (`VistaResultado`) va igual: `lazy()` desde un módulo frontera (`pdf-a-markdown/vista.ts`) y sus dependencias pesadas solo con `import()` desde ella (markdown-it, desde `vista-previa.tsx`). Lee el mismo `Blob` que se descarga; nunca lo vuelve a pedir, porque la descarga es única.
- La CSP de la web está en `infra/Caddyfile` (bloque de la web) y es parcial; lo que falta es de la tarea 18. Una herramienta que necesite cargar otra cosa (imágenes de otro origen o `data:`, peticiones a otro sitio) exige cambiarla junto con `infraestructura.test.ts` y el script de los contenedores. `sin-terceros.test.ts` falla si el HTML o el CSS del build usan `data:`.
- `pdf-a-markdown/leer-resultado.ts` repite de `rapido.py` los topes, `documento.md` y la forma de las rutas de imagen (`imagenes-<id>/imagen-NNN.png|jpg`); `leer-resultado.bordes.test.ts` lee `rapido.py` y falla si dejan de coincidir. Si cambia uno, cambian los dos.
- pytest usa `--import-mode=importlib`: las pruebas no pueden importar `conftest.py`, solo usar sus fixtures.
- Un archivo de pruebas que une de verdad precarga `unir/protocolo` (y pdf.js si lo usa) en un `beforeAll` con tope amplio: la primera carga de pdf-lib pasa de los 5 s de una prueba cuando corren todos los archivos a la vez.
- Las pruebas de componentes usan happy-dom con `// @vitest-environment happy-dom` al principio de cada archivo; el resto se ejecuta en `node`.
- Las páginas dinámicas que salen del registro llevan `ensureStatic = "navigation"`, porque `dynamicParams = false` no es compatible con `cacheComponents`.
- Con `cacheComponents`, Next oculta las páginas con `<Activity>` en vez de desmontarlas: un componente con estado del usuario lo deja a cero en la limpieza de un `useLayoutEffect`.
- `src/proxy.ts` deja pasar bajo `/herramientas/` solo los ids del registro, comparados sin decodificar, y reescribe el resto a `/no-encontrada`: 404 con título y una sola entrada en la caché de Next. Importa el registro, así que lo que importa `index.ts` de cada herramienta tiene que poder cargarse también ahí.
- El título de la pestaña sale de la plantilla `textos.sitio.plantillaTitulo` en `layout.tsx`; cada página da solo su parte.
- La prueba `src/textos/sin-textos-sueltos.test.ts` falla si hay texto visible fuera de `es.ts`.
- `ports` solo en `infra/compose.override.yaml`, y siempre con `127.0.0.1:` delante. Nunca en `compose.yaml`: Compose suma las listas al fusionar y acabarían publicados en producción.
- Los contenedores tienen el disco de solo lectura: lo que haya que escribir va a un tmpfs declarado en compose. Next no escribe en disco gracias a `experimental.isrFlushToDisk: false` en `next.config.ts` (ver `docs/decisiones/0001-cache-de-next-solo-en-memoria.md`); no se quita.
- `infra/errores/error.html` repite los textos de `textos.errorGlobal`. `src/textos/pagina-error-proxy.test.ts` falla si dejan de coincidir.
- `src/infraestructura.test.ts` (web) y `tests/test_imagen.py` (API) fijan sin Docker el endurecimiento de compose, Caddy y las imágenes. Un cambio en `infra/` o en un Dockerfile se hace junto con sus pruebas.
- Las acciones de la CI van fijadas por SHA completo y las imágenes base (también Caddy) por etiqueta y digest, sin `# syntax=` en los Dockerfile; las pruebas lo exigen (ver `docs/decisiones/0003-publicar-las-imagenes-comprobadas.md`).
- `main` tiene un ruleset en GitHub, sin excepciones: solo cambia con un pull request fusionado con merge y con Web, API y Contenedores en verde.
- Dependabot agrupa los menores y parches de npm y de uv en un pull request (grupo `menores`); cada versión mayor llega en el suyo y se revisa sola, y Ruff (0.x) va siempre aparte. `@types/node` no salta de versión mayor: sigue a la de Node. PyMuPDF, PyMuPDF4LLM y `pymupdf-layout` van juntos en el grupo `pymupdf` (PyMuPDF4LLM exige la misma versión exacta de PyMuPDF) y onnxruntime en su propio pull request, los dos fuera de `menores`; `infraestructura.test.ts` lo comprueba. Al subirlos hay que revisar lo que `pdf_a_markdown/rapido.py` sustituye de ellos. Al subir PyMuPDF hay que regenerar los esperados de referencia de `pdf-a-markdown` y leer el diff.
- Node, Python y uv tienen la misma versión exacta en los Dockerfile y en `ci.yml`, y las pruebas lo exigen. Un pull request de Dependabot que cambie una de ellas en un Dockerfile necesita el mismo cambio en `ci.yml` (con uv, también el `checksum`).
- La carpeta de trabajos (`NAVAJA_CARPETA_TRABAJOS`; fuera del contenedor, `navaja-trabajos` en el temporal del sistema) debe ser del usuario de la API y con permisos 0700: si no, la API no arranca.
- En las pruebas, la API se crea con `crear_app(Config(carpeta_trabajos=...))` dentro de `TestClient`; sin `config`, lee las variables al arrancar, no al importar.
- La herramienta `ejemplo-servidor` solo se publica con `NAVAJA_HERRAMIENTA_EJEMPLO=1`: la pone `compose.override.yaml` y un fixture automático de `conftest.py`. Nunca en `compose.yaml` ni en `compose.prod.yaml`; `infraestructura.test.ts` lo comprueba.
- Ningún registro lleva el id de un trabajo (es la llave del resultado), rutas, nombres, contenido ni opciones: se registra con `registrar_trabajo` o con un mensaje fijo, sin la excepción. Por eso la imagen arranca uvicorn con `--no-access-log`; no se quita.
- Los errores de la API son siempre `{"codigo": "..."}`. La subida es el cuerpo crudo de la petición: ni `UploadFile` ni `python-multipart`, que pasarían por `/tmp`. El proceso de un trabajo responde en JSON, nunca en pickle (ver `docs/decisiones/0005-trabajos-en-proceso-aparte-y-descarga-unica.md`).
- El proceso de cada trabajo se aísla con Landlock, seccomp y subreaper en `seguridad/aislamiento.py` (ver `docs/decisiones/0006-aislar-los-trabajos-con-landlock-y-seccomp.md`). Solo vale con un hilo: si al aislarse hay otro vivo, el trabajo falla, así que nada arranca hilos antes de `aislar_proceso`.
- El trabajo no lee `/proc` ni nada fuera de su carpeta y de las rutas de `aislamiento.py`, y no tiene sockets, inotify, fanotify ni io_uring. Una herramienta que necesite otra ruta o alguna de esas llamadas exige revisar Landlock o el filtro de seccomp, con su prueba.
- En Linux, sin Landlock, con ABI menor que 6 o sin filtro de seccomp para la arquitectura la API no arranca, salvo con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`. Esa variable no va en ningún compose; `infraestructura.test.ts` lo comprueba.
- Una herramienta declara en `programas` los programas externos que lanza (`comprimir`: `gs`). Sus pruebas usan los fixtures `requerir_programas` o `ghostscript`: se saltan sin el programa y fallan si la variable `CI` está definida. El job API de la CI y la imagen de la API instalan Ghostscript.
- Ghostscript, siempre con `-dSAFER`, con el entorno propio de la herramienta (nunca el del servidor ni `GS_OPTIONS`) y con un tope sacado de `plazo_con_margen` (`herramientas/plazo.py`), por debajo del tiempo del trabajo.
- Una herramienta que necesite más tiempo que el del servidor lo pone en su ficha (`Limites.tiempo_maximo_s`; `pdf-a-markdown`, 240 s), y manda sobre `NAVAJA_TIEMPO_MAXIMO_S` aunque la variable sea menor. La cola lo usa para matar el proceso, el proceso para `tiempo_restante` y el gestor para no admitir un trabajo que caducaría antes de terminar (`caduca_antes_de_terminar`, en `reservar` y otra vez en `encolar`). Lo que tenga plazo dentro de una herramienta lo saca de `plazo_con_margen`.
- `pdf-a-markdown` importa PyMuPDF, PyMuPDF4LLM, onnxruntime y numpy solo en `rapido._cargar_motor`, dentro de `ejecutar` y después de `aislar_proceso`: nada que carguen el registro, la API o el proceso del trabajo antes de aislarse puede importarlos (`test_el_registro_y_la_api_no_cargan_el_motor`). Va con un solo hilo (variables de OpenMP y OpenBLAS a 1 y `onnxruntime.InferenceSession` sustituida), con la telemetría de onnxruntime apagada (`ORT_DISABLE_TELEMETRY=1` y `disable_telemetry_events()`) y con `HOME`, XDG y el directorio actual en `.motor`, que se borra. Nada de eso se quita (ver `docs/decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md`).
- En el Markdown de `pdf-a-markdown`, todo el texto del PDF se escapa. Lo único activo es lo que genera la herramienta, marcado en origen con los no-caracteres de `_MARCAS` (que antes se quitan de todo el texto del PDF). Las líneas de imagen se reconocen solo enteras y con una ruta del `.zip`, que lleva un id al azar; el enlace de Obsidian se escribe a partir de ellas. Algo nuevo que deba salir activo se marca igual y con su prueba, y si debe verse en la vista previa se admite también en `pintar.ts`; nunca se deja de escapar el texto. Excepción conocida: el énfasis escrito en el PDF (`_palabra_`, `*palabra*`) sale sin escapar; apuntado en `docs/tareas.md` (xfail de `test_el_enfasis_escrito_en_el_pdf_sale_escapado`).
- Los esperados de referencia de `pdf-a-markdown` (`apps/api/tests/referencia/pdf_a_markdown/`) se regeneran con `NAVAJA_ACTUALIZAR_REFERENCIA=1` (la prueba salta; con `CI` falla) y el diff se revisa a mano. `texto-con-enfasis-literal.md` va escrito a mano y no se regenera. Llevan espacios al final de algunas líneas (así escribe PyMuPDF4LLM): no se recortan.
- En la API, un PDF se abre siempre con `abrir_pdf` (`seguridad/validacion.py`), nunca con `pikepdf.open`, y solo dentro del proceso del trabajo: corta los avisos y el registro de qpdf (llevan la ruta y trozos del contenido) y abre sin `inherit_page_attributes`. Sus excepciones llevan la ruta: se pasan a un código fuera del `except`, sin registrarlas ni encadenarlas. En una entrada, `len(pdf.pages)` solo después de la validación común (que cuenta antes con un recorrido con tope): con una página repetida millones de veces gasta gigas antes de poder mirar el límite.
- Los PDF de prueba de la API salen del fixture `pdfs` de `conftest.py`: `pdfs.con_pikepdf(...)` para PDF válidos (páginas, relleno, ajustes) y `pdfs.a_mano(...)` para escribir los objetos uno a uno, también rotos.
- Una prueba con `xfail(strict=True)` marca un fallo conocido y apuntado en `docs/tareas.md`. Cuando se arregla, la prueba pasa y obliga a quitar la marca; no se cambia por `skip`.
- `ci.yml` se escribe en el YAML sencillo que las pruebas saben leer: claves sin comillas, sin mapeos de flujo (`{ ... }`) y sin `${{ }}` dentro de `run:` (los valores van por `env:`). Solo puede haber ese workflow: las pruebas no leerían otro.
