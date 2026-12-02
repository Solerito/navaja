# Tareas

Una rama y un pull request por tarea (`tarea/NN-nombre`). Las horas son una estimación de trabajo equivalente de una persona. El diseño está en `docs/arquitectura.md`.

Estados: pendiente, en curso, en revisión (pull request abierto), fusionada, sin integrar (hecha y subida en su rama, sin pull request), aparcada (a medias en su rama, sin pull request).

## Fase 0: cimientos

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 01 | Skills aprobadas, subagentes, `CLAUDE.md`, documentación inicial | 2 | fusionada |
| 02 | Estructura del repo, Biome, Ruff, Vitest, pytest, licencia AGPL | 3 | fusionada |
| 03 | Contrato y registro de herramientas en web y servidor, con una herramienta de ejemplo que pasa las pruebas de contrato | 4 | fusionada |
| 04 | Interfaz base: inicio con tarjetas, página genérica de herramienta, zona de subida, etiquetas de privacidad, textos en `es.ts`, móvil primero | 5 | fusionada |
| 05 | Docker: Dockerfiles, compose con Caddy, comprobaciones de salud, usuario sin privilegios | 3 | fusionada (#5) |
| 06 | CI en GitHub Actions: lint, tipos, pruebas y construcción de imágenes | 2 | fusionada (#6) |

Se cierra cuando: `docker compose up` levanta los tres contenedores sanos, la web carga en local, la herramienta de ejemplo pasa las pruebas de contrato y la CI sale en verde.

## Fase 1a: unir PDF

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 07 | Unir en el navegador dentro de un worker, con miniaturas y reordenar arrastrando (también táctil) | 7 | fusionada (#11) |
| 08 | Errores claros (PDF protegido, archivo roto, demasiado grande para el móvil) y pruebas | 4 | fusionada (#12) |
| 08b | Unir rechaza cualquier PDF cifrado, como el servidor | 2 | fusionada (#13) |

La 08b sale de una decisión del 2026-11-29: unir rechaza con `pdf-protegido` cualquier PDF cifrado, también si solo tiene contraseña de propietario (restricciones de imprimir, copiar o editar), igual que el servidor, y ya no descifra en el navegador. Ver las decisiones [0004](decisiones/0004-unir-con-cantoo-pdf-lib.md) y [0007](decisiones/0007-rechazar-cualquier-pdf-cifrado.md).

## Fase 1b: comprimir

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 09 | Sistema de trabajos: cola, estados, temporales en memoria, borrado automático, rutas de la API | 6 | fusionada (#6) |
| 10 | Compresión con Ghostscript en tres niveles; si el resultado pesa más, se devuelve el original y se avisa | 4 | fusionada (#6 y #9) |
| 11 | Validación de entrada (PDF de verdad, páginas, protegido) y pruebas de integración | 3 | fusionada (#10) |

## Fase 1c: PDF a Markdown, modo Rápido

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 12 | Conversión con PyMuPDF4LLM: títulos, listas, tablas sencillas e imágenes | 6 | fusionada (#20) |
| 13 | Salida para Obsidian: `.md` o `.zip` con imágenes, enlaces `![[imagen]]` o estándar, vista previa y copiar | 5 | fusionada (#33) |
| 14 | Pruebas con PDF de referencia y aviso cuando el PDF es escaneado | 4 | en revisión (#37) |

La 12 añade la herramienta de servidor `pdf-a-markdown` con PyMuPDF4LLM 2.2 y su modelo de maquetación (onnxruntime), dentro del proceso aislado ([decisión 0008](decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md)); un tiempo máximo opcional por herramienta en la ficha (240 s para esta), y que la cola no admita un trabajo que caducaría antes de terminar. Límite de 150 páginas, decidido por Unai con medidas: con un hilo, unos 0,44 s por página en blanco, entre 0,76 y 1,1 s por página densa y hasta 3,8 s en casos raros. Los detalles, en `docs/arquitectura.md` («PDF a Markdown en el servidor»).

La 14 añade a `pdf-a-markdown` la clasificación de páginas escaneadas, antes del modelo de maquetación y en una sola pasada con MuPDF. Una página es escaneada si tiene 20 caracteres o menos y sus imágenes tapan al menos la mitad; si las tapan entre la mitad y tres cuartas partes, además no puede tener más de 16 imágenes. Si ninguna página tiene texto y alguna es escaneada, el PDF da el error `pdf-escaneado` y no hay descarga; si solo algunas lo son, sale el Markdown con el aviso `paginas-escaneadas` (decisión de Unai, 2026-12-02). Las líneas que se repiten en las páginas casi enteras (sellos) no cuentan. Hay pruebas nuevas con un corpus de referencia generado en código con PyMuPDF, sin binarios de terceros: los `.md` esperados están en `apps/api/tests/referencia/pdf_a_markdown/` y se comparan exactos. Los textos de error y aviso están en `es.ts`, y `antesDeSubir` dice que no se lee el texto de las imágenes (no hay OCR). Los detalles, en `docs/arquitectura.md` («PDF a Markdown en el servidor»).

La 13 añade a `pdf-a-markdown` dos opciones: `enlaces` (`estandar`, `![](...)`, u `obsidian`, `![[...]]`) e `imagenes` (`incluir` u `omitir`, que da siempre `documento.md` sin extraer imágenes ni avisar). Las imágenes van en `imagenes-<id>/`, con un id de 6 caracteres al azar en cada conversión, para que dos conversiones en la misma carpeta del vault no se pisen. En la web, debajo de la descarga, la vista previa y «Copiar Markdown», con markdown-it (dependencia nueva, aprobada por Unai el 2026-12-02) y un lector de `.zip` propio ([decisión 0009](decisiones/0009-vista-previa-con-markdown-it-y-lector-de-zip-propio.md)), y una CSP parcial en Caddy. Los detalles, en `docs/arquitectura.md` («PDF a Markdown en el servidor», «Vista previa del Markdown en el navegador» y «Delante, Caddy»).

## Fase 1d: PDF a Markdown, modo Preciso

| N.º | Tarea | Horas | Estado |
|---|---|---|---|
| 15 | Prueba corta con clave real: comparar modelos sobre 5 PDF y elegir | 3 | pendiente |
| 16 | Interfaz `ProveedorIA` con NVIDIA y Gemini, envío página a página, limpieza de la respuesta | 6 | aparcada |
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

Sin tarea asignada:
- Hecho: un id desconocido bajo `/herramientas/` da la página 404 de la web, con su título. `src/proxy.ts` reescribe a `/no-encontrada` todo id que no esté en el registro.
- Cuando exista `/privacidad`, la etiqueta de privacidad debe enlazar a esa página.
- Hecho: una URL con `%` mal formado (`/herramientas/%ZZ`, `/herramientas/%E0%A4`) da 404 en vez de 500: `src/proxy.ts` la trata como un id desconocido. Fuera de `/herramientas/` no se ha visto el fallo.
- Si algún día hay acciones de servidor, la sustitución de los 5xx de la web en Caddy debe limitarse a respuestas `Content-Type: text/html`.
- Hecho: la imagen final de la web borra npm, npx, corepack y yarn, que no usa; `infraestructura.test.ts` lo comprueba.
- Hecho: mientras sale «Procesando…» hay un botón «Cancelar», que vuelve a la elección con los mismos archivos. Unir termina su worker; en el servidor, la web manda `DELETE /api/trabajos/{id}`, que para el trabajo y borra su carpeta.
- Las miniaturas de PDF escaneados con imágenes JPX o JBIG2 pueden salir vacías, y algún texto con fuentes no incrustadas, con otra fuente: pdf.js va sin los descodificadores wasm ni los datos de fuentes, para no pedir nada a la red (ver la [decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)). La unión no se ve afectada.
- Turbopack copia también el `.ts` original de los workers (`worker.ts` y `pdf-worker.ts` de unir) a `/_next/static/media`. Es código del repo, que es público, así que no expone nada, pero son archivos que se sirven sin necesidad.
- `pdfjs-dist` trae como dependencia opcional `@napi-rs/canvas`, un binario nativo que `npm ci` descarga en la fase de construcción. No se usa en el navegador ni acaba en la imagen.
- `contrato.test.ts` y `contrato.bordes.test.ts` precargan `unir/protocolo` en un `beforeAll` para que la primera carga de pdf-lib no pase de los 5 s de una prueba: quitar unir obligaría a tocar esas pruebas genéricas. Si molesta, sacarlo a un ayudante en `herramientas/pruebas/`.
- Comprobado: Dependabot lee bien los bloques `npm` y `uv` de `dependabot.yml`; sus ejecuciones salen en verde y ya abrieron los pull requests #16 a #19.
- Los registros de acceso de uvicorn escriben la ruta completa, que lleva el id del trabajo (la llave de su resultado). En la imagen van desactivados con `--no-access-log`, y lo fija `test_el_servidor_no_escribe_la_ruta_ni_la_consulta` (`tests/test_imagen.py`), que arranca uvicorn con los argumentos del CMD. El servidor de desarrollo los sigue escribiendo.

Para cerrar la fase 0 (en el equipo de desarrollo no hay Docker; los contenedores solo se han levantado en la CI):
- Que los tres contenedores arranquen sanos; la web cargue en http://127.0.0.1:8080; el Caddyfile sea válido; con `web` o `api` parados salga la página de error en español (con GET, HEAD y POST); una ruta de más de 512 caracteres dé 414, y `/_next/image` dé 404. Lo comprueba la CI en cada pull request (job Contenedores) con `.github/scripts/comprobar-contenedores.sh`, y pasa en los pull requests #9 y #10. Tras fusionar el #6 falló el job API en `main`; lo arregló el #9. En una máquina con Docker se puede lanzar el mismo script tras `docker compose up --build --wait` desde `infra/`.

Para después de la tarea 06 (CI):
- La publicación en GHCR funciona: sale en verde en todos los push a `main` desde el #9.
- Visibilidad de los paquetes de GHCR (`navaja-web` y `navaja-api`). Nacen privados. Decidido hacerlos públicos, para que el servidor descargue las imágenes sin guardar ningún secreto; el código ya es público. Falta hacerlo a mano, porque la API de GitHub no lo permite y no tiene vuelta atrás: en GitHub, Packages → cada paquete → Package settings → Change visibility → Public. Hace falta antes del despliegue (tarea 21).
- Hecho el 2026-11-29: reglas de la rama `main` en GitHub (ruleset `main`, sin excepciones, tampoco para el administrador): solo cambia con pull request, fusionado con merge; exige que pasen los checks Web, API y Contenedores; no admite push forzado ni borrarla. Las acciones piden aprobación para la CI de cualquier colaborador externo («Require approval for all external contributors»).
- Hecho el 2026-11-29: Dependabot vigila también npm (`apps/web`) y uv (`apps/api`), con 7 días de espera, menores y parches en un solo pull request y cada versión mayor en el suyo (Ruff, siempre aparte: sigue en 0.x y un menor puede cambiar reglas o formato); `@types/node` no salta de versión mayor, porque sigue a la de Node. Las versiones de las dependencias de las dependencias (por ejemplo `culori`, `node-html-better-parser` y `tslib`, que `@cantoo/pdf-lib` pide con `>=`) solo las fijan los lockfiles: para ellas están activadas las alertas de Dependabot y sus actualizaciones de seguridad.
- Solo se publica la imagen amd64. Si el servidor fuera ARM, habría que construir también esa arquitectura.
- Hecho el 2026-11-29: la licencia es `AGPL-3.0-only`, la misma en las etiquetas OCI de las dos imágenes, en `apps/web/package.json`, en `apps/api/pyproject.toml` y en el README. Las pruebas exigen exactamente esa.

Para cerrar la tarea 07 (a mano, en un navegador real; las pruebas automáticas corren en Node y happy-dom, sin worker ni canvas de verdad):
- Que la unión corra en el worker y la página siga respondiendo mientras tanto, y que las miniaturas se pinten sin ninguna petición a otro dominio (pestaña de red).
- Reordenar arrastrando con ratón y con el dedo en un móvil, y con el teclado y los botones subir, bajar y quitar.
- Con un lector de pantalla real: las instrucciones del asa y los anuncios al coger, mover, soltar y cancelar.
- La lista con miniaturas a 360 px de ancho.

Para cerrar la tarea 08 (a mano, en un navegador real; las pruebas corren en Node y happy-dom):
- Errores de memoria de verdad en Chrome, Safari y Firefox, con archivos grandes en un móvil: que salga «sin memoria» y no «algo ha fallado», también cuando muere el worker.
- El aviso de memoria en móviles reales: `navigator.deviceMemory` en Chrome para Android y `pointer: coarse` en Safari y Firefox de móvil.
- Con un lector de pantalla real: que lea el mensaje de error con el nombre del archivo, y el aviso de memoria al aparecer.

Para la tarea 11 (validación) y la fase 2 (herramientas de servidor):
- Hecho en la tarea 11: la validación común abre cada PDF con pikepdf dentro del proceso del trabajo y rechaza los dañados (`pdf-danado`), los cifrados de cualquier forma, también solo con contraseña de propietario (`pdf-protegido`, ver `docs/decisiones/0007-rechazar-cualquier-pdf-cifrado.md`), los que no tienen páginas (`sin-paginas`) y los que pasan del límite sumando todos los archivos (`demasiadas-paginas`). Las páginas se cuentan con un recorrido propio y con tope antes de `len(pdf.pages)`, contra un árbol con una misma página repetida millones de veces. `comprimir` compara las páginas de la entrada y del resultado (si no coinciden o el resultado no se puede abrir, devuelve el original con `original-devuelto`) y, si la entrada tenía una firma digital y se devuelve el comprimido, avisa con `firma-invalidada`. La página de `comprimir` lo dice antes de subir. `aislar_proceso` cuenta también los hilos del sistema (`/proc/self/task`), no solo los de Python. Queda levantada la condición de no desplegar `comprimir` sin esta tarea.
- Queda de la tarea 11:
  - La bitácora sigue escribiendo las páginas como `-`: se cuentan en el proceso del trabajo, que no las devuelve al servidor.
  - Un PDF con un cifrado que qpdf no conoce (por ejemplo, con certificado, `/Adobe.PubSec`) sale como `pdf-danado`, no como `pdf-protegido`.
  - Los casos de `/Encrypt` que solo ve unir (una revisión que quita el cifrado, un objeto con forma de diccionario de cifrado sin trailer que lo nombre) dan `pdf-protegido` en la web y el servidor puede aceptarlos (por ejemplo, para comprimir), porque mira el trailer más reciente con qpdf (ver la [decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)).
  - `firma-invalidada` solo mira `/Perms`, `SigFlags` y el árbol de campos del formulario (`/AcroForm` → `/Fields`). Una firma cuyo widget solo está en las anotaciones de una página (`/Annots`), sin colgar de `/Fields`, no se detecta y el comprimido sale sin aviso.
  - `comprimir` abre la entrada dos veces con pikepdf: una en la validación común y otra para contar sus páginas y buscar la firma. Se podría pasar a la herramienta lo que ya ha leído la validación.
  - pikepdf trae Pillow y lxml como dependencias: más parsers en C dentro de la imagen, aunque Navaja no los usa directamente y los PDF solo se abren dentro del proceso aislado. Dependabot vigila las dependencias de uv desde el 2026-11-29 (ver «Para después de la tarea 06»).
- El proceso de cada trabajo es `daemon=True`, y un proceso así no puede crear procesos de `multiprocessing`. OCRmyPDF los usa (fase 2): habrá que lanzarlo con `subprocess` o cambiar cómo se crea el proceso.
- Las herramientas lanzan los programas con `subprocess`, con stdout y stderr a `DEVNULL` (como `comprimir`) y un entorno propio sin variables del servidor. Cada herramienta declara en `programas` los que lanza: sin ellos, sus pruebas se saltan fuera de la CI y fallan dentro.
- El presupuesto de bytes de la carpeta de trabajos cuenta la subida y el resultado, pero no lo que escribe un trabajo mientras dura: los temporales de Ghostscript y, un momento, la entrada y el comprimido a la vez; en `pdf-a-markdown`, el `.zip` a medias, que puede llegar a unos 48 MiB (32 MiB de imágenes y 16 MiB de Markdown) antes de comprobar el tope del resultado. Hoy queda el margen del tmpfs (512 MiB para un presupuesto de 448 MiB); si no basta, hay que contarlos.
- Hecho en la tarea 12: un trabajo ya no puede caducar en la cola antes de ejecutarse. Al empezar la subida y otra vez al terminarla, si lo que tiene delante (repartido entre los simultáneos), su propio tiempo máximo, lo que ha tardado la subida y 60 s para descargar pasan de la caducidad, se rechaza con `cola-llena` («El servidor está ocupado ahora mismo»). Queda que la cola se llena pronto: con los valores por defecto, tres trabajos de `pdf-a-markdown` (240 s) bastan para que se rechace cualquier otro, y una sola IP puede hacerlo (ver la tarea 18).
- Una herramienta que pone su tiempo en la ficha (`pdf-a-markdown`, 240 s) no hace caso de `NAVAJA_TIEMPO_MAXIMO_S`, aunque el operador lo baje. Es a propósito (la herramienta sabe lo que necesita), pero el operador no tiene forma de acortarla sin cambiar el código. Si hace falta, un tope del servidor que también limite las fichas.
- Los límites del proceso del trabajo (`RLIMIT_AS`, `RLIMIT_FSIZE`, `RLIMIT_CPU` y `oom_score_adj`) solo se aplican en Linux, y nunca se han probado dentro del contenedor. Si Ghostscript necesita más memoria virtual que los 768 MiB por defecto, se sube `NAVAJA_MEMORIA_TRABAJO_MB`.
- Hecho: al cancelar en la web (con el botón o yendo a otra página de la web), la web manda `DELETE /api/trabajos/{id}` con `keepalive`, y el servidor para el trabajo y borra su carpeta. Al cerrar o recargar la pestaña no sale, y tampoco si se cancela entre el 202 y que la web lea el id: entonces el trabajo caduca como antes.

Queda de la tarea 12 (PDF a Markdown):
- El texto monoespaciado dentro de una celda de tabla sale como texto escapado, no como código en línea: PyMuPDF4LLM escribe las celdas durante el análisis, antes de que se marque el código.
- Decidido (2026-11-30): las URL sueltas del texto (`https://...`) se quedan como están. Obsidian las convierte en enlaces al pintar el `.md`, pero solo se abren si se pulsan: nada se carga al abrir el archivo, que es lo que promete la herramienta. Escaparlas (`https\://`) estropearía el texto que se copia.
- Hecho: un `---` al principio del documento sale escapado (`\---`), para que Obsidian no lea lo que sigue como propiedades (YAML).

Para la tarea 13 (salida para Obsidian, vista previa y copiar):
- Hecho: la vista previa sanea por su cuenta el Markdown, aunque el servidor ya lo neutraliza (`pdf-a-markdown/pintar.ts`):
  - sin HTML crudo, salvo `<br>`, `<sup>`, `<u>` y `<mark>` sin atributos;
  - imágenes solo con rutas que cumplan `^imagenes-[a-z0-9]{6}/imagen-\d{3}\.(png|jpg)$` y estén en el `.zip` ya descargado, servidas como `blob:` con el tipo que corresponde a la extensión (`image/png` o `image/jpeg`), nunca desde la red;
  - los bloques de código como texto plano, sin mermaid ni fórmulas;
  - enlaces, también los automáticos, solo para `http` y `https`, con `rel="noopener noreferrer nofollow"`;
  - y la CSP con `img-src 'self' blob:`, puesta en Caddy.
- Hecho: los enlaces de Obsidian (`![[imagen]]`) salen de la misma línea de imagen que ya se reconocía en origen: la línea entera con una ruta del `.zip`, que el PDF no puede escribir de antemano porque no conoce el id al azar de la carpeta.
- Queda de la tarea 13:
  - En la vista previa, el envoltorio de las tablas anchas (`<div class="tabla">`, en `pintar.ts`) no recibe foco: en Safari no se desplaza con el teclado (tarea 19).
  - Los títulos del documento salen como `<h1>` a `<h6>` dentro de la página, por debajo de «Vista previa», y se mezclan con los de la página al navegar por títulos con un lector de pantalla. Se podrían bajar de nivel al pintar (tarea 19).
  - `ceder()` en `leer-resultado.ts` usa `setTimeout(0)`, que el navegador limita a una vez por segundo en una pestaña en segundo plano: con un `.zip` en el tope, la vista previa tarda cerca de un minuto si se cambia de pestaña mientras se prepara. La descarga no se ve afectada.
  - Comprobar a mano a través del proxy, con la consola abierta, que la CSP no da violaciones en las miniaturas de unir, en las imágenes de la vista previa y en la página de error 5xx. También `DecompressionStream`, el portapapeles y la vista previa a 360 px y con un lector de pantalla (tarea 19).
  - Deuda: `Grupo` de `pdf-a-markdown/selector-opciones.tsx` repite el `fieldset` de `comprimir/selector-nivel.tsx`. Se podría llevar a `componentes/`.
  - `npm audit` avisa de `ws` 8.22.2 (gravedad alta), que trae `happy-dom`, solo para las pruebas. Ya estaba antes de esta tarea.

Queda de la tarea 14 (PDF a Markdown, escaneados y referencia):
- El texto del PDF con `_palabra_` o `*palabra*` sale sin escapar y se ve en cursiva, perdiendo los signos. Es fidelidad, no seguridad: nada se activa. Lo fija `test_el_enfasis_escrito_en_el_pdf_sale_escapado`, con `xfail(strict=True)`.
- Una frase que empieza por `# ` o `1. ` pasa a título o lista del modelo y pierde su marca. No hay prueba.
- Texto convertido en trazos vectoriales: el `.md` sale vacío y sin aviso, porque la página no es escaneada (no tiene imágenes que la tapen) ni tiene texto.
- Una capa de texto basura sobre un escaneado (espacios de ancho cero, `�` o puntos): cuenta como texto, así que el `.md` sale casi vacío sin aviso.
- Falsos positivos: la caja envolvente de imágenes giradas puede ser hasta el doble de lo que se ve; diapositivas hechas de imágenes, o una foto a página completa, con títulos de 20 caracteres o menos, cuentan como escaneadas. Una portada corta con más páginas escaneadas da error `pdf-escaneado`.
- Un escaneado de una sola página con un sello de más de 20 caracteres pasa como página con texto, porque con una sola página no hay con qué comparar el sello.
- El aviso `paginas-escaneadas` tapa `imagenes-omitidas` (el resultado solo lleva un aviso), así que si además faltan imágenes, la web no lo dice.
- Las pruebas de escaneados tardan unos 110 s en local, porque `insert_image` es lento al montar muchas imágenes.

Para el servidor en general (desde la tarea 12):
- Pasar pip-audit u osv-scanner sobre `uv.lock` en la CI: la API trae ahora más código nativo (onnxruntime, numpy, protobuf) y Dependabot solo avisa de lo que ya conoce GitHub.

Aislamiento de los trabajos (hecho en la tarea 10; ver `docs/decisiones/0006-aislar-los-trabajos-con-landlock-y-seccomp.md` y `docs/arquitectura.md`, «El proceso de cada trabajo»):
- Landlock, seccomp (sin `setsid`, `setpgid`, `inotify`, `fanotify`, `socket`, `socketpair` ni `io_uring_setup`) y `PR_SET_CHILD_SUBREAPER` en el proceso de cada trabajo, que además cierra los descriptores heredados (la tubería del resource tracker); el servidor mata a todos sus descendientes antes de matarlo a él. Solo en Linux.
- Las pruebas de Landlock, de seccomp y de los nietos solo corren en Linux: se comprobarán por primera vez en la CI (job API, en el runner) y dentro del contenedor en el job Contenedores (la compresión de punta a punta del script).
- Si el kernel no tiene Landlock o lo tiene con una ABI anterior a la 6 (kernel 6.12), la API no arranca: con ABI menor que 6, un trabajo podría mandar señales a otros procesos del mismo usuario, también al servidor (se exige desde el 2026-11-29). Para arrancar igualmente hay que poner `NAVAJA_PERMITIR_SIN_LANDLOCK=1` en el servicio `api` (no está en ningún compose); entonces la API avisa de lo que falta («Landlock sin red» con ABI menor que 4, «Landlock sin señales» con ABI menor que 6). La API registra siempre la ABI al arrancar («Landlock: ABI N.»).
- Antes de desplegar (tarea 21), comprobar que el kernel del servidor y Docker lo permiten: la API debe arrancar sin la variable y registrar una ABI 6 o mayor.
- El filtro de seccomp solo conoce x86_64 y aarch64. En otra arquitectura la API no arranca (desde el 2026-11-29), salvo con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`: entonces el filtro no se pone (sigue el subreaper, que alcanza a los nietos mientras el proceso del trabajo vive) y la API lo avisa al arrancar.
- Comprobado: con `--no-install-recommends` no faltan las fuentes estándar, porque `fonts-urw-base35` es dependencia obligatoria en Debian trixie (`ghostscript` → `libgs10` → `libgs10-common`). Solo queda fuera la recomendada `fonts-droid-fallback`, la fuente de reserva para chino, japonés y coreano sin incrustar; si hiciera falta, se añadiría a mano.
- Decidido (2026-11-30): no se usa `pidfd_open` en `matar_descendientes`. Para que la señal fuera a otro proceso, un PID leído en `/proc` tendría que liberarse y volver a darse en los microsegundos hasta el `kill`. Linux reparte los PID en orden y no repite uno hasta dar la vuelta a `pid_max` (millones en 64 bits), y un descendiente muerto no suelta su PID hasta que alguien lo recoge. No compensa tocar el aislamiento por ese riesgo.

Para la tarea 16 (proveedor de IA):
- Está a medias en la rama `tarea/16-proveedor-ia` (commit `2496d30`, sin revisar ni documentar). Se retoma después de la tarea 15, cuando se haya elegido el modelo.
- El guardián pidió, para cuando se retome:
  - Que la clave del proveedor no llegue al proceso del trabajo: leerla de un archivo fuera de las rutas que Landlock deja leer al trabajo, o quitarla del entorno con `os.environ.pop` en el servidor antes del primer trabajo. El proceso del trabajo nace con una copia del entorno del servidor (`spawn`) y solo lo vacía después.
  - Llamar a la IA desde el proceso principal de la API, nunca desde el del trabajo, que no tiene sockets (decisión 0006).
- La red `interna` tiene `internal: true`: hoy ningún contenedor sale a internet. El modo Preciso necesitará una red de salida solo para `api`, sin quitar `internal` a la interna.

Para la tarea 17 (consentimiento del modo Preciso):
- La etiqueta de IA debe decir qué se envía y a quién, cuando se sepa.

Para la tarea 18 (límites y cabeceras de seguridad):
- Hecho en la tarea 13: Caddy pone a la web una CSP parcial, `img-src 'self' blob:; connect-src 'self'; media-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'`, también en la página que sustituye a los 5xx de la web (ver `docs/arquitectura.md`, «Delante, Caddy»). La fijan `infraestructura.test.ts` y el script de los contenedores.
- Queda de la CSP:
  - `script-src` con nonce, sin `'unsafe-inline'` ni `'unsafe-eval'` (pdf.js 6 ya no usa `eval`): Next pone scripts en línea;
  - `style-src` y `default-src`;
  - `worker-src 'self'`, comprobando que basta con los workers de Turbopack (cargan sus trozos con `importScripts` desde `/_next/static`);
  - quizá también en las páginas de `handle_errors` (servicio caído, ruta larga), que hoy van sin CSP porque son HTML fijo.
- Next guarda en un `Map` sin límite (`SharedCacheControls`) una entrada por cada ruta distinta: unos 0,6 KB con rutas cortas, más con rutas largas (Caddy corta en 512 caracteres). Con muchísimas URL inventadas bajo `/herramientas/*`, la web puede agotar sus 512 MB y reiniciarse. Hecho en parte: `src/proxy.ts` reescribe a una ruta fija los ids que no están en el registro, así que las URL inventadas bajo `/herramientas/*` ya no suman entradas. Faltan los límites por IP también para la web.
- En la API, un tope de subidas simultáneas por IP y un presupuesto de bytes por IP: hoy una sola IP puede ocupar toda la cola y todo el presupuesto de la carpeta de trabajos.
- Una reserva o un trabajo vivo por IP como mucho: con el control de admisión de la tarea 12, tres trabajos de `pdf-a-markdown` (240 s) llenan la espera y la cola rechaza a todos los demás.
- Caddy pasa `CF-Connecting-IP` y `X-Real-IP` tal como llegan. Hace falta una red propia para el conector del túnel y el proxy, `trusted_proxies` con el conector y `client_ip_headers CF-Connecting-IP`. En uvicorn, nunca `--forwarded-allow-ips '*'`.

Para la tarea 19 (extremo a extremo y accesibilidad):
- Revisar la interfaz a 360 px y con un lector de pantalla real, también la vista previa de PDF a Markdown (ver «Queda de la tarea 13»: tablas anchas con el teclado y niveles de los títulos).
- Comprobar en una navegación real con `<Link>` que el flujo vuelve a cero al ocultarse con `<Activity>`.

Para la tarea 21 (despliegue):
- Antes de desplegar, un enlace «Código fuente» en la web que lleve al repositorio: la licencia AGPL obliga a ofrecer el código a quien usa el servicio por la red, y el servidor ejecuta ahora código AGPL de Artifex (PyMuPDF).
- Reconstruir y publicar las imágenes una vez por semana para que Ghostscript reciba los parches de Debian, con una etiqueta nueva por reconstrucción (la `sha-` de un push no se reescribe) y decidir cómo la recoge el servidor.
- Comprobar que `docker info` no avisa de que falta el límite de swap y que `memory.swap.max` del contenedor de la API vale 0. Si el kernel no cuenta la swap, Docker ignora `memswap_limit` y el tmpfs de los trabajos podría acabar en la swap.
- `docker.service` hereda `LimitCORE=infinity`; por eso compose pone `ulimits core: 0`. Comprobar que dentro de los contenedores `ulimit -c` da 0.
- Comprobar a mano que Caddy no corta una descarga larga: un resultado descargado a través del proxy con `curl --limit-rate` durante más de 2 minutos debe llegar entero. Caddy ya no tiene `read_body` ni `write` (en Go cuentan desde el principio de la petición y cortaban la descarga, que además gasta la única descarga del resultado); lo fija `test_caddy_no_corta_las_descargas_largas`. La CI no lo hace porque alargaría el job de contenedores más de 2 minutos por una sola comprobación.

Skills:
- `playwright-best-practices` y `vitest` pasaron las auditorías pero no se leyeron enteras; no están instaladas. Se pueden revisar al llegar a las pruebas.
