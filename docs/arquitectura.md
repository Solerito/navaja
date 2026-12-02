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
- una ficha: id, nombre, dónde se ejecuta (navegador o servidor), qué archivos acepta y sus límites (tamaño, páginas y, en el servidor, si la herramienta lo necesita, su propio tiempo máximo);
- sus opciones y, en la web, si tiene, el componente para elegirlas (`Opciones`);
- una función `ejecutar(archivos, opciones) → archivo`.

Un registro lista las herramientas activas y una única página genérica (`/herramientas/[id]`) pinta siempre el mismo flujo: subir → opciones → procesar → descargar. Añadir una herramienta es crear una carpeta y apuntarla en el registro. El servidor sigue el mismo patrón en Python.

Lo esencial del contrato:
- Una herramienta nunca se llama directamente: todo pasa por `ejecutarHerramienta` (web) o `ejecutar_herramienta` (servidor), que valida el número de archivos, el tamaño (por archivo y, si la ficha lo pone, entre todos) y la cabecera `%PDF-` antes de ejecutar, y comprueba el resultado después. En la web, las páginas las cuenta cada herramienta al leer el PDF (unir, en su motor).
- El servidor, además, abre cada PDF con pikepdf (`seguridad/validacion.py`) dentro del proceso aislado del trabajo, nunca en el de la API, porque es leer un archivo de un desconocido con un parser en C. Rechaza el que no se puede leer (`pdf-danado`), el cifrado de cualquier forma (`pdf-protegido`, también si solo tiene restricciones: ver la [decisión 0007](decisiones/0007-rechazar-cualquier-pdf-cifrado.md)), el que no tiene páginas (`sin-paginas`) y el que pasa del límite de páginas, sumando todos los archivos (`demasiadas-paginas`). Las páginas se cuentan primero con un recorrido propio del árbol que se para en el límite: `len(pdf.pages)` hace una copia por cada referencia repetida, y un árbol con una misma página repetida un millón de veces gastaría unos 2 GB antes de poder rechazarlo. Por lo mismo se abre sin `inherit_page_attributes`.
- Las herramientas de navegador también rechazan cualquier PDF cifrado con `pdf-protegido`, sin intentar descifrarlo: unir mira el `/Encrypt` al leer (`unir/abrir.ts`), en todas las vistas que tiene (el trailer de pdf-lib, el del último `startxref` y, si no, cualquier objeto con forma de cifrado), y da `pdf-danado` si está mal hecho (ver las decisiones [0004](decisiones/0004-unir-con-cantoo-pdf-lib.md) y [0007](decisiones/0007-rechazar-cualquier-pdf-cifrado.md)).
- Una herramienta de navegador puede traer su propia lista de archivos elegidos (`listaArchivos`), por ejemplo con miniaturas y para ordenarlos; si no, el flujo usa la genérica. Sus dependencias pesadas se cargan solo al usarlas, para que no lleguen a todas las páginas.
- Cualquier herramienta puede traer una vista del resultado (`VistaResultado`), que el flujo pinta debajo de la descarga con el mismo `Blob` que se descarga. Se carga igual que `listaArchivos`, aparte y solo al llegar un resultado; si no llega, queda la descarga. Hoy solo la tiene PDF a Markdown.
- La ficha no lleva textos: el nombre, la descripción y los mensajes de error salen de `textos/es.ts`, para que la interfaz esté en un solo sitio.
- Los valores de `donde` y los códigos de error son los mismos en los dos lados, en kebab-case, para que la web pueda traducir lo que mande el servidor.

## Dónde se ejecuta cada herramienta

| Herramienta | Dónde | Motor |
|---|---|---|
| Unir y reordenar | Navegador | `@cantoo/pdf-lib` ([decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)), pdf.js para las miniaturas y dnd-kit para ordenar |
| Comprimir (3 niveles) | Servidor | Ghostscript |
| PDF a Markdown, modo Rápido | Servidor | PyMuPDF4LLM 2.2 con el modelo de maquetación de PyMuPDF, que corre con onnxruntime ([decisión 0008](decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md)) |
| PDF a Markdown, modo Preciso | Servidor y proveedor de IA externo | API gratuita de NVIDIA, página a página; Gemini como reserva |

Comprimir usa los ajustes de `pdfwrite` que trae Ghostscript, sin retocarlos, porque están probados en muchos PDF y se explican en una línea: `baja` es `/printer` (reduce las imágenes de más resolución a unos 300 ppp), `media` es `/ebook` (a unos 150 ppp; el nivel por defecto) y `alta` es `/screen` (a unos 72 ppp). Ghostscript va siempre con `-dSAFER`, `-dBATCH`, `-dNOPAUSE` y `-dQUIET`, por `subprocess` con una lista de argumentos, sin entrada, con la salida a `/dev/null`, con un entorno sin `GS_OPTIONS` y un tiempo máximo. Si lo comprimido pesa igual o más que el original, o no cabe en el tope de tamaño de archivo del trabajo (el kernel mata a Ghostscript con SIGXFSZ), se devuelve el original (`original.pdf`) con el aviso `original-devuelto`; si no, `comprimido.pdf`. También se devuelve el original si pikepdf no puede abrir lo comprimido o no tiene las mismas páginas que la entrada: Ghostscript repara como puede los PDF rotos y podría dejarse páginas por el camino. Ghostscript nunca escribe sobre la entrada, aunque esta se llame como una salida.

`pdfwrite` reescribe el PDF entero, así que una firma digital deja de valer en el comprimido. Si la entrada tenía una firma de verdad (un campo `/Sig` con valor, un `/Perms` con `/DocMDP` o `/UR3`, o el bit AppendOnly de `SigFlags`), el resultado lleva el aviso `firma-invalidada`; un campo de firma vacío no cuenta. Si el formulario pasa de 100.000 campos, se avisa igualmente: mejor un aviso de más que perder una firma sin decirlo. La página de `comprimir` lo dice antes de subir, junto con que no admite PDF protegidos ni de más de 300 páginas.

Fase 2: dividir, extraer y rotar (navegador), marca de agua (navegador), OCR en español (servidor, OCRmyPDF), PDF a Excel/CSV (servidor, pdfplumber o Camelot), PDF a Word (servidor, pdf2docx), proteger o quitar contraseña (navegador si es viable, si no servidor).

## Unir en el navegador

Unir es la primera herramienta de navegador y no sale del equipo del usuario. Por qué `@cantoo/pdf-lib` y qué añade el motor a la biblioteca (comprobar que no falta ninguna página, rehacer los formularios, quitar metadatos, JavaScript y otras acciones que salen del documento, y avisar de las firmas que dejan de valer) está en la [decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md). Cómo encajan las piezas:
- La unión corre en un Web Worker que se crea para cada unión y se termina al acabar o al cancelar: la página sigue respondiendo y la memoria se libera.
- Las miniaturas (primera página de cada archivo) las pinta pdf.js en su propio worker, servido desde la web como un archivo más, sin pedir nada a la red. Si una tarda más de 15 segundos, se da por fallida y ese worker se termina: las siguientes usan uno nuevo y no esperan detrás.
- La lista se ordena con dnd-kit: arrastrando con ratón o con el dedo, con el teclado, o con los botones subir, bajar y quitar. Los movimientos se anuncian al lector de pantalla.
- La lista con miniaturas, dnd-kit y pdf.js se descargan solo cuando hay archivos elegidos en esta herramienta; `@cantoo/pdf-lib`, solo dentro del worker al unir.
- Límites, pensados para la memoria de un móvil: de 2 a 20 archivos, 50 MB por archivo, 200 MB y 500 páginas entre todos. El resultado se llama `unido.pdf` y no lleva los metadatos de los originales. Si algún original tenía una firma digital, lleva el aviso `firma-invalidada`.

## PDF a Markdown en el servidor

Modo Rápido (`herramientas/pdf_a_markdown/`), con PyMuPDF4LLM 2.2 y el modelo de maquetación de PyMuPDF, que corre con onnxruntime en la CPU y clasifica cada bloque de la página (título, encabezado, lista, tabla, imagen, cabecera, pie...). Por qué así y cómo encaja en el proceso aislado (el motor se importa dentro de `ejecutar`, con un solo hilo y con la telemetría de onnxruntime apagada) está en la [decisión 0008](decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md). Va sin OCR: lo que no tiene texto no sale, y los PDF escaneados se detectan antes (ver el párrafo siguiente). En la web, el resultado se ve debajo de la descarga y se puede copiar (ver «Vista previa del Markdown en el navegador»).

Páginas escaneadas: antes del modelo (que no gasta tiempo en un PDF que no puede leer), MuPDF clasifica cada página en una sola pasada. Es escaneada si tiene 20 caracteres o menos y sus imágenes tapan al menos la mitad de la página. Si la tapan entre la mitad y tres cuartas partes, además no puede tener más de 16 imágenes, porque una galería de fotos no es un escaneado. Las líneas que se repiten en las páginas casi enteras (sellos como «Escaneado con CamScanner») no cuentan para el umbral. Si ninguna página tiene texto y alguna es escaneada, el PDF da el error `pdf-escaneado` y no se descarga nada. Si solo algunas lo son, el Markdown sale con el aviso `paginas-escaneadas`. La regla exacta está en el docstring de `rapido.py`, que manda sobre este texto. Las pruebas de escaneados (`test_pdf_a_markdown_escaneados*.py`) cubren la regla y sus bordes. Las de referencia (`test_pdf_a_markdown_referencia.py`) comparan el Markdown de un corpus generado en código con PyMuPDF con sus `.md` esperados en `apps/api/tests/referencia/pdf_a_markdown/`, exactos; se regeneran a mano con `NAVAJA_ACTUALIZAR_REFERENCIA=1` y el diff se revisa.

- **Resultado.** `documento.md` o, si se extrae alguna imagen, `documento.zip` con `documento.md` y la carpeta `imagenes-<id>/` (`imagen-001.png`, `imagen-002.jpg`...), enlazadas con rutas relativas. Los nombres nunca salen del PDF; las entradas del `.zip` llevan una fecha fija, no la hora del servidor.
- **Carpeta con id.** El `<id>` son 6 caracteres `[a-z0-9]` de `secrets`, nuevos en cada conversión y elegidos dentro del proceso aislado. Así, dos conversiones descomprimidas en la misma carpeta del vault de Obsidian no se pisan las imágenes. No se registra.
- **Opciones.** `enlaces`: `estandar` (`![](imagenes-<id>/imagen-001.png)`, el valor por defecto, que entiende cualquier editor) u `obsidian` (`![[imagenes-<id>/imagen-001.png]]`). `imagenes`: `incluir` (por defecto) u `omitir`, que no extrae ninguna imagen ni deja líneas de imagen: el resultado es siempre `documento.md` y no lleva el aviso `imagenes-omitidas`, porque lo ha pedido el usuario. Con `omitir`, la web desactiva la elección de enlaces.
- **Cabeceras y pies de página.** Se conservan, salvo los que repiten el texto de uno anterior sin contar las cifras («Página 3 de 10»), que solo salen la primera vez. El modelo marca a veces como cabecera texto que no lo es (una línea suelta, el remitente de una carta), y perder contenido es peor que repetir una cabecera. El precio: «Capítulo 1» y «Capítulo 2» como cabecera cuentan como la misma.
- **Páginas giradas.** PyMuPDF4LLM quita el giro antes de analizar y solo lee líneas horizontales, así que una página girada en un visor, con el texto escrito en horizontal, perdía todo su texto. Esas páginas se dejan sin giro antes de analizar y sus imágenes se pintan con el giro original, como se ven. Si el texto está escrito para el giro (una tabla apaisada), se deja y PyMuPDF4LLM la endereza.
- **Otra vez la validación.** MuPDF vuelve a abrir el PDF y mira de nuevo el cifrado y las páginas, porque repara a su manera y puede ver otra cosa que qpdf. Si no puede contar o cargar las páginas (por ejemplo, un `/Count` que no coincide con las que hay), da `pdf-danado`. Una página de más de 25 millones de puntos cuadrados (unos 1,75 m de lado; un A0 tiene 8 millones) da `desconocido`: el modelo pinta cada página y no cabría en la memoria del trabajo.
- **Imágenes.** El modelo marca las zonas de imagen (fotos, gráficos, fórmulas) y cada una se pinta a 150 ppp como mucho. Se guarda en JPEG (calidad 85) solo si ocupa menos de la mitad que en PNG, lo que pasa con las fotos; los gráficos, con colores planos, se quedan en PNG, sin pérdida. Los topes se miran antes de pintar: 200 imágenes y 32 MiB entre todas, y 4 millones de píxeles por imagen (si pasa, se pinta a menos resolución). No se extraen las diminutas (menos de 24 pt de lado, unos 8 mm) ni las de un solo color. Una imagen repetida (un logotipo en cada página) se guarda una vez, comparando la huella de la imagen guardada. Con los topes llenos solo se pintan las zonas que parecen repetidas de una ya guardada: mismo tamaño y mismas dimensiones de las imágenes del PDF que caen en ella, una clave que se lee de las cabeceras sin descomprimir nada. Lo que no cabe o no se puede pintar se deja fuera, y el resultado lleva el aviso `imagenes-omitidas`.
- **Topes del resultado.** El `.md`, 16 MiB; el `.zip`, 50 MiB, el tamaño máximo de la subida. Si pasa, `desconocido`.
- **Tiempo.** 240 s, puestos en su ficha (ver «Límites»). La conversión se para 10 s antes (o a la mitad, si queda poco) con una alarma `SIGALRM` que corta también a mitad del análisis, y además mira el reloj entre imagen e imagen; responde `tiempo-agotado`. Si falla por lo que sea, borra lo que haya escrito: no queda ni el `.zip` a medias.
- **Nada del PDF sale como marcado activo.** El `.md` se abrirá en Obsidian o en un visor, y el texto de un PDF ajeno no debe convertirse allí en una imagen remota, un `<script>`, un enlace `javascript:` o de Obsidian, un bloque `dataviewjs` o una consulta `$=` de Dataview. Fuera del código se escapan las barras invertidas, todos los `[`, todos los acentos graves y todos los `<` (salvo `<br>`, `<sup>`, `<u>` y `<mark>` sin atributos, que genera PyMuPDF4LLM), y una línea que empieza por `~~~` lleva una barra delante. Los `>` se dejan: sin `<` no cierran nada y PyMuPDF4LLM los usa en las notas al pie.
- **Lo que genera la herramienta se marca en origen.** Solo queda activo lo que pone la herramienta, que lo marca al generarlo con no-caracteres de Unicode (U+FDD0 a U+FDD3 y U+FFFF); antes se quitan esos caracteres de todo el texto del PDF, así que cualquier marca que llegue a la limpieza es propia. Son las líneas de imagen con rutas que están en el `.zip`: se reconocen solo si la línea entera es la que escribe PyMuPDF4LLM con una ruta propia, y con `obsidian` se cambia por `![[ruta]]` en ese momento. El PDF no puede escribir una línea así de antemano, porque no conoce el id al azar de la carpeta; un `![[...]]` del PDF sale escapado. También quedan activas las `|` que separan las celdas (las de dentro de una celda salen como `\|`), los bloques de código (el texto monoespaciado, tal cual, entre vallas más largas que cualquier serie de acentos de dentro y sin lenguaje) y el código en línea (igual; si empieza por `=` o `$=`, como una consulta de Dataview, sale como texto escapado). Para marcar las tablas y los bloques se sustituyen dos funciones internas de PyMuPDF4LLM; lo que aún no cubre está en `docs/tareas.md`.

## Vista previa del Markdown en el navegador

Debajo de la descarga, PDF a Markdown enseña el documento pintado y un botón «Copiar Markdown». Todo sale del mismo archivo que ya se ha descargado del servidor, sin pedir nada más a la red: la descarga es única. Por qué markdown-it y un lector de `.zip` propio, y qué se descartó, está en la [decisión 0009](decisiones/0009-vista-previa-con-markdown-it-y-lector-de-zip-propio.md).

- **Leer el resultado** (`pdf-a-markdown/leer-resultado.ts`). Un `.md` se lee tal cual. Un `.zip` se lee a mano y solo si es como los del servidor: sin zip64, sin cifrar, entradas guardadas o con deflate que cuadran con su cabecera local y no se solapan, y solo `documento.md` y rutas que cumplan `^imagenes-[a-z0-9]{6}/imagen-\d{3}\.(png|jpg)$`. Antes de descomprimir mira los topes del servidor (`.md` de 16 MiB, 200 imágenes, 50 MiB entre todo); descomprime con `DecompressionStream` sin pasar del tamaño declarado y comprueba el CRC-32. Si algo no cuadra, la vista dice que no se puede mostrar y la descarga sigue igual.
- **Pintar** (`pdf-a-markdown/pintar.ts`, con markdown-it). El texto sigue siendo de un PDF ajeno, así que se sanea otra vez aunque el servidor ya lo haya hecho: sin HTML crudo salvo `<br>`, `<sup>`, `<u>` y `<mark>` sin atributos; imágenes (`![](...)` y `![[...]]`) solo con rutas del `.zip`, servidas como `blob:` con el tipo de su extensión, y las demás como texto; enlaces solo `http` y `https`, en otra pestaña y con `rel="noopener noreferrer nofollow"`; el código como texto plano, sin mermaid ni fórmulas. Las tablas van dentro de una caja con desplazamiento horizontal. Se pintan como mucho 200.000 caracteres; la descarga y la copia llevan el documento entero.
- **Copiar** lleva el Markdown entero al portapapeles; con imágenes, avisa de que solo va el texto. Si el navegador no deja usar el portapapeles, lo dice y remite a la descarga.
- **Carga.** La vista se carga aparte (`VistaResultado`, con `lazy()` desde `vista.ts`) y markdown-it solo con `import()` desde ella: no llega a las demás páginas. Las URL `blob:` de las imágenes se liberan al cerrar la vista.

## Trabajos en el servidor

Un trabajo es un PDF subido que procesa una herramienta de servidor. Todo vive en la memoria de la API y en su carpeta de trabajos, sin base de datos ni Redis. Lo difícil de deshacer (proceso aparte, subida en crudo, descarga única y caducidad) está en la [decisión 0005](decisiones/0005-trabajos-en-proceso-aparte-y-descarga-unica.md). Los valores por defecto están en «Límites».

### La API

| Ruta | Qué hace |
|---|---|
| `POST /api/trabajos?herramienta=<id>` | Crea el trabajo y responde 202 con su `id` y su estado. El cuerpo es el PDF tal cual, con `Content-Type: application/pdf`; las opciones, si las hay, van como objeto JSON en la cabecera `X-Navaja-Opciones`. |
| `GET /api/trabajos/{id}` | Estado: `en-cola`, `procesando`, `terminado` o `error`, con su `donde`, su `progreso` (hoy ninguna herramienta lo da), si ha fallado, su `codigo` y, si ha terminado, su `aviso` (o `null`). |
| `GET /api/trabajos/{id}/resultado` | Descarga el resultado como adjunto, una sola vez. |
| `DELETE /api/trabajos/{id}` | Cancela: para el trabajo si sigue en marcha y borra su carpeta, también con el resultado listo. Responde 204. La web lo manda con `keepalive` al pulsar «Cancelar» o al ir a otra página de la web. Al cerrar o recargar la pestaña no sale: el trabajo caduca. Un trabajo cancelado en cola guarda su hueco hasta que un trabajador lo saca. |

- Un trabajo lleva un solo archivo: las herramientas de servidor previstas (comprimir y Markdown) reciben uno. El nombre del archivo no llega al servidor; la descarga lleva el nombre que fija la herramienta.
- El id son 256 bits al azar y es la única llave del resultado. Por eso no aparece en ningún registro.
- La descarga es única: en cuanto se pide, el trabajo deja de existir para cualquier otra petición, y su carpeta se borra al acabar la respuesta, también si se corta a medias. No admite descargas por trozos (`Range`), que gastarían la única descarga.
- Todas las respuestas llevan `Cache-Control: no-store`, y la descarga, `X-Content-Type-Options: nosniff`.
- La web habla con estas rutas desde `apps/web/src/lib/cliente-api.ts`, que no acepta ningún estado, `donde`, código o aviso que no conozca. La interfaz ejecuta toda herramienta con `ejecutarHerramienta`, que pasa las de servidor a `ejecutarEnServidor` (cargado con `import()`): valida la entrada igual, crea el trabajo, pregunta por el estado cada segundo (dice si está subiendo, en cola, procesándose o descargando) y descarga el resultado al terminar. Al salir de la página (o al ocultarla Next con `<Activity>`) deja de preguntar.
- Un trabajo terminado puede llevar un `aviso` en su estado, para que la web lo explique junto al resultado. Hay cuatro: de `comprimir`, `original-devuelto` (el resultado no mejoraba el archivo, porque pesaba igual o más o le faltaban páginas, y se devuelve el original sin cambios) y `firma-invalidada` (la entrada tenía una firma digital y en el resultado ya no vale); de `pdf-a-markdown`, `imagenes-omitidas` (el Markdown no lleva todas las imágenes: pasaban de los topes o no se han podido extraer; con la opción `omitir` no se avisa), y `paginas-escaneadas` (algunas páginas son escaneadas y su texto no se ha podido leer; gana a `imagenes-omitidas` y sale también con `omitir`). Los avisos son los mismos literales en los dos lados (`Aviso` en `tipos.py` y `tipos.ts`).

Los errores son siempre `{"codigo": "..."}` en kebab-case, nunca rutas, nombres ni mensajes de excepciones:

| Código | Estado HTTP | Cuándo |
|---|---|---|
| `herramienta-no-encontrada` | 404 | La herramienta no está publicada. |
| `tipo-no-admitido` | 415 | El cuerpo no es `application/pdf`. Exigirlo obliga además a la comprobación previa de CORS desde otra web. |
| `opciones-no-validas` | 400, o en el estado | La cabecera de opciones no es un objeto JSON corto. Si lo es pero no vale para la herramienta, el trabajo acaba en `error` con este código. |
| `sin-archivos` | 400 | El cuerpo está vacío. |
| `demasiado-grande` | 413 | El cuerpo pasa del tope (el menor entre el del servidor y el de la herramienta). Se corta en cuanto lo pasa, sin leer el resto. |
| `subida-lenta` | 408 | La subida no termina dentro de su tiempo máximo. |
| `cola-llena` | 503 | No queda hueco en la cola, en el presupuesto de bytes o en la carpeta de trabajos, o el trabajo caducaría antes de terminar con lo que tiene delante (ver «El proceso de cada trabajo»). |
| `trabajo-no-encontrado` | 404 | El trabajo no existe, ya se descargó o ya se borró. |
| `trabajo-no-terminado` | 409 | Se pide el resultado antes de que el trabajo termine. |
| `tiempo-agotado` | en el estado | El trabajo pasó de su tiempo máximo (el de la ficha de su herramienta o, si no lo pone, el del servidor) y se mató, o la herramienta se paró antes de llegar a él. |
| `ruta-no-encontrada`, `metodo-no-admitido` | 404, 405 | Ruta o método que no existen bajo `/api`. |
| `desconocido` | 500, o en el estado | Cualquier otro fallo. |

Los demás códigos de la herramienta llegan en el estado de un trabajo con `error`: `no-es-pdf`, `demasiados-archivos` y los de la validación con pikepdf (`pdf-danado`, `pdf-protegido`, `sin-paginas` y `demasiadas-paginas`, explicados en «Herramientas como módulos»).

### El proceso de cada trabajo

- La cola admite un número fijo de trabajos sin terminar (las subidas en curso cuentan) y ejecuta uno a la vez, dos como mucho: cada uno es un proceso con su propia memoria.
- Cada trabajo tiene un tiempo máximo: el de la ficha de su herramienta si lo pone (`Limites.tiempo_maximo_s`; `pdf-a-markdown`, 240 s) y, si no, el del servidor (`NAVAJA_TIEMPO_MAXIMO_S`). La ficha manda aunque el operador baje la variable. De ese tiempo salen el plazo que leen las herramientas (`tiempo_restante`) y el límite de CPU del proceso.
- La cola no admite un trabajo que caducaría antes de terminar, porque la caducidad cuenta desde la subida y el trabajo espera a los que tiene delante. Suma lo que queda por procesar (el tiempo máximo de cada trabajo en cola y lo que les queda a los que se procesan), lo reparte entre los trabajos simultáneos y le añade el tiempo máximo del nuevo, lo que lleva desde que empezó su subida y 60 s para descargar. Si pasa de la caducidad, `cola-llena`. Se mira al empezar la subida (`reservar`) y otra vez al terminarla (`encolar`), ya con lo que ha tardado. Las otras subidas en curso no cuentan: la cola ordena por el final de la subida, así que unas subidas lentas no bloquean a las demás. Con los valores por defecto, tres trabajos de 240 s llenan la espera.
- Cada trabajo arranca un proceso de Python nuevo, que no hereda la memoria del servidor, donde están los trozos de las demás subidas en curso. Antes de tocar el PDF, el proceso:
  - cierra todo descriptor heredado salvo la tubería de respuesta y la entrada y salida estándar (con `spawn` heredaba la tubería del resource tracker de multiprocessing, que corre sin encierro);
  - crea su propio grupo de procesos, para que al matarlo caigan también los programas que lance;
  - manda su salida a `/dev/null`, porque una traza podría llevar rutas o trozos del contenido;
  - se pone límites de memoria, de tamaño de archivo y de CPU, y se ofrece el primero al OOM killer: si falta memoria, que caiga un trabajo antes que el servidor;
  - se marca como no volcable, para que otro proceso con el mismo usuario no lea su memoria;
  - vacía su entorno (salvo `PATH` y `LANG`) y lleva temporales, caché y directorio de trabajo a su carpeta.
- Devuelve el resultado por una tubería en JSON, nunca en pickle, y el servidor lo vuelve a comprobar como si viniera de un desconocido: que el archivo esté dentro de la carpeta del trabajo, con un tipo MIME permitido y un nombre válido.
- Al pasar del tiempo máximo se mata el grupo entero y el trabajo acaba con `tiempo-agotado`. Al terminar bien también se mata el grupo, para que no quede vivo ningún programa lanzado.
- Justo antes de ejecutar la herramienta, se aísla de los demás trabajos y del servidor, con los que comparte usuario (`seguridad/aislamiento.py`, con `ctypes` y sin dependencias; los motivos y lo descartado, en la [decisión 0006](decisiones/0006-aislar-los-trabajos-con-landlock-y-seccomp.md)). Todo se hereda en los programas que lance:
  - Landlock: solo lee y escribe en su carpeta (sin ejecutar lo que escriba ahí) y solo lee y ejecuta Python, el paquete y las rutas del sistema que necesitan las herramientas (`/usr`, el cargador de bibliotecas, fuentes y configuración de Ghostscript, `/dev/null`). Nada de `/proc`, donde se verían las órdenes de otros trabajos con la ruta de su carpeta. Con ABI 4 o superior, tampoco se conecta ni escucha por TCP; con ABI 6, ni manda señales ni se conecta a sockets abstractos fuera de su trabajo.
  - seccomp (con EPERM): `setsid` y `setpgid`, así que nada sale de su grupo de procesos y `killpg` lo alcanza todo, aunque el propio proceso haya muerto; `inotify` y `fanotify`, con los que vería crearse las carpetas de los demás trabajos y conocería sus id (la llave de cada resultado); `socket` y `socketpair`, porque Landlock solo limita TCP y quedarían UDP y los sockets UNIX con ruta; e `io_uring_setup`, que permitiría crear sockets sin pasar por `socket`. Ni Python ni Ghostscript necesitan nada de eso en un trabajo. Los números de cada llamada están comprobados con las tablas del kernel para x86_64 y aarch64; en otra arquitectura no hay filtro y la API no arranca (salvo con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`, que lo avisa). Los sockets abstractos quedan cerrados en la práctica por esto (sin `socket` ni `socketpair`); el alcance de Landlock con ABI 6 es una segunda capa.
  - Landlock y seccomp solo encierran al hilo que los pone (y lo que lance después): si el proceso tuviera más de un hilo, el trabajo falla. Se cuentan los hilos de Python y también los del sistema (`/proc/self/task`, antes de que Landlock cierre `/proc`), porque una biblioteca nativa como las de pikepdf podría arrancar hilos que Python no ve. pikepdf se carga antes de aislarse; PyMuPDF, PyMuPDF4LLM y onnxruntime, después, dentro de `ejecutar` y con un solo hilo ([decisión 0008](decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md)).
  - `PR_SET_CHILD_SUBREAPER`: los descendientes huérfanos cuelgan de él. Tras responder, el proceso espera a que el servidor lo mate, y el servidor mata antes a todos sus descendientes (los busca en `/proc`).
  - Si algo de esto falla, el trabajo falla: mejor que correr sin aislar. Antes de aplicar nada, el trabajo vuelve a comprobar lo que el servidor exige al arrancar (Landlock con ABI 6 y filtro de seccomp) y, si falta algo, falla sin ejecutar la herramienta.
- Sin Landlock en el kernel, con una ABI menor que 6 o sin filtro de seccomp para la arquitectura, la API no arranca, salvo con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`. Con la variable arranca, los trabajos usan lo que haya y la API lo avisa: sin Landlock, que los trabajos corren sin él; con ABI menor que 4, que pueden abrir conexiones TCP («Landlock sin red»); con ABI menor que 6, que pueden mandar señales al servidor («Landlock sin señales»), y sin filtro de seccomp, que pueden abrir sockets. Al arrancar registra siempre la ABI de Landlock en una línea fija. Tampoco arranca si la carpeta de trabajos cae dentro de una ruta que los trabajos pueden leer: cada uno leería las carpetas de los demás.
- Kernel necesario: 6.12 o posterior (Landlock ABI 6), en x86_64 o aarch64, para tener todo lo anterior; se exige desde el 2026-11-29 (ver la [decisión 0006](decisiones/0006-aislar-los-trabajos-con-landlock-y-seccomp.md)). Se eligió fallar cerrado porque la promesa de privacidad depende de que un trabajo no alcance a los otros ni al servidor: quien despliega en un kernel más antiguo decide a sabiendas.
- Los límites y el aislamiento solo se aplican en Linux.

### Temporales y borrado

- Cada trabajo tiene una carpeta, con su id como nombre y permisos 0700, dentro de `NAVAJA_CARPETA_TRABAJOS` (en el contenedor, el tmpfs `/trabajos`). Esa carpeta base debe ser del usuario de la API y tener permisos 0700, o la API no arranca: fuera del contenedor está por defecto en el temporal del sistema, con un nombre predecible que otro usuario podría ocupar antes.
- La subida se escribe por trozos directamente en la carpeta del trabajo, con un nombre fijo. Nada pasa por `/tmp`.
- Un presupuesto de bytes evita que se llene la carpeta de trabajos: cada subida aparta su tope al empezar, se ajusta a lo recibido y después al tamaño del resultado. Lo que escribe un trabajo mientras se procesa (los temporales de Ghostscript, el `.zip` a medias de `pdf-a-markdown`) aún no cuenta: queda el margen del tmpfs (apuntado en `docs/tareas.md`).
- Se borra:
  - al descargar el resultado, en cuanto acaba la respuesta;
  - al cancelar desde la web (`DELETE /api/trabajos/{id}`): si se está procesando, se mata;
  - en cuanto un trabajo falla o una subida se rechaza o se corta (el trabajo con `error` se queda en memoria, sin archivos, para que la web vea su código);
  - la entrada, en cuanto el trabajo termina bien: solo queda el resultado;
  - por caducidad, contada desde la subida y no desde el final, esté el trabajo como esté (si se está procesando, se mata). La limpieza pasa cada 30 segundos, y la API no arranca si la caducidad más ese intervalo pasan de 15 minutos;
  - todo, al arrancar y al apagar la API. Solo se borran entradas con forma de id, por si la variable apuntara por error a otra carpeta.

### Qué se registra

- Una línea por cada trabajo terminado y por cada subida rechazada por tamaño, tiempo o cola llena: herramienta, tamaño, páginas, duración y resultado. Las páginas salen aún como `-`: se cuentan en el proceso del trabajo, que no se las devuelve al servidor (pendiente en `docs/tareas.md`).
- Nunca el id del trabajo, el nombre del archivo, su contenido ni las opciones.
- Una excepción sin controlar se registra con un mensaje fijo, sin su texto ni su traza, que podrían llevar la ruta del trabajo y con ella su id.
- La imagen arranca uvicorn sin registro de acceso, porque la ruta lleva el id. Caddy no tiene registro de acceso y solo escribe errores.
- La CI hace trabajos de punta a punta a través del proxy (con la herramienta de ejemplo, con `comprimir` y con `pdf-a-markdown`, que convierte un PDF con texto y una imagen dentro del contenedor, con enlaces de Obsidian) y comprueba que los registros de la API y del proxy no contienen el id, el nombre, el contenido, la opción elegida ni la carpeta al azar de las imágenes.

### Delante, Caddy

- Corta en 51 MiB el cuerpo de `/api/*`, por si fallara el tope de 50 MiB de la API.
- No tiene tiempos máximos de lectura ni de escritura: en Go cuentan desde el principio de la petición y cortarían una descarga lenta, gastando la única descarga. La subida lenta ya la corta la API.
- Pone a la web una CSP parcial: `img-src 'self' blob:; connect-src 'self'; media-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'`. Las imágenes solo pueden ser de la propia web o `blob:` (las miniaturas de unir y la vista previa de PDF a Markdown), nunca de otro dominio ni `data:`, y las peticiones solo van al mismo origen. Va diferida, así que también la lleva la página en español que sustituye a los 5xx de la web; no la llevan las de `handle_errors` (servicio caído, ruta larga), que son HTML fijo. Faltan `default-src`, `script-src`, `style-src` y `worker-src`: Next pone scripts en línea y necesitan un nonce (tarea 18). La API responde JSON y no la lleva.

La herramienta de ejemplo de servidor, que solo copia el PDF, se publica únicamente con `NAVAJA_HERRAMIENTA_EJEMPLO=1`: en `compose.override.yaml` (local y CI) y en las pruebas. En producción no existe.

## Privacidad

- Cada herramienta lleva una de estas etiquetas, según dónde se procese:
  - «Se procesa en tu navegador. El archivo no sale de tu equipo.»
  - «Se procesa en nuestro servidor. El archivo y el resultado se borran al descargarlo, al cancelar o, como mucho, a los 15 minutos.»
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
| Tiempo máximo de una herramienta que lo pone en su ficha: `pdf-a-markdown` | 4 minutos; manda sobre `NAVAJA_TIEMPO_MAXIMO_S`, también si la variable es menor | fijo en la ficha (`Limites.tiempo_maximo_s`) |
| Admisión en la cola | `cola-llena` si el trabajo, tras esperar a los que tiene delante, no terminaría antes de caducar con 60 s de margen para descargar | sale de la caducidad, del tiempo de cada trabajo y de `NAVAJA_TRABAJOS_SIMULTANEOS` |
| Memoria virtual del proceso de cada trabajo (solo Linux) | 768 MiB | `NAVAJA_MEMORIA_TRABAJO_MB` |
| Tamaño de cada archivo que escribe un trabajo (solo Linux) | 100 MiB | fijo |
| Bytes de todos los trabajos a la vez | 448 MiB, de un tmpfs de 512 MB | `NAVAJA_PRESUPUESTO_TRABAJOS_MB` |
| Caducidad desde la subida | 870 s; con la limpieza cada 30 s, todo se borra como mucho a los 15 minutos | `NAVAJA_CADUCIDAD_S` |
| Arrancar sin Landlock o con ABI menor que 6 (solo Linux) | No: la API no arranca | `NAVAJA_PERMITIR_SIN_LANDLOCK=1` |
| Tiempo de Ghostscript en `comprimir` y de la conversión en `pdf-a-markdown` | Lo que le queda al trabajo menos 10 s (o la mitad, si queda poco) | sale del tiempo máximo del trabajo |
| Páginas de un trabajo, sumando todos sus archivos: comprimir / Markdown Rápido / Preciso | 300 / 150 / 30 | fijo en la ficha de cada herramienta; Preciso, aún sin programar |
| PDF a Markdown: imágenes extraídas | 200 y 32 MiB entre todas; 4 millones de píxeles y 150 ppp por imagen | fijo (`pdf_a_markdown/rapido.py`) |
| PDF a Markdown: resultado | `.md` de 16 MiB; `.zip` de 50 MiB | fijo |
| PDF a Markdown: área de una página | 25 millones de puntos cuadrados | fijo |
| Campos del formulario que se recorren buscando una firma en `comprimir` | 100.000; si hay más, se avisa de la firma | fijo |
| Trabajos por IP | 10 cada 10 minutos, 40 al día | — (tarea 18) |
| Cupo global del modo Preciso | 300 páginas al día | — (tarea 17) |

La carpeta de los trabajos llega en `NAVAJA_CARPETA_TRABAJOS`. La memoria y los núcleos de cada contenedor están en «Contenedores».

La IP real del visitante solo se acepta de la cabecera del proxy de confianza cuando la petición llega por el túnel.

## Tecnologías

| Pieza | Elegida | Descartadas y motivo |
|---|---|---|
| Web | Next.js 16, TypeScript estricto, Tailwind 4, shadcn/ui | Vite + React; Astro (poca interactividad) |
| Calidad web | Biome, Vitest, Playwright | ESLint (TypeScript 7 choca con typescript-eslint) |
| PDF en navegador | `@cantoo/pdf-lib` ([decisión 0004](decisiones/0004-unir-con-cantoo-pdf-lib.md)), pdf.js, dnd-kit | `pdf-lib` (abandonada, y con los PDF cifrados de propietario devuelve páginas en blanco); Ghostscript en WebAssembly (descarga grande y lento en móvil) |
| Servidor | Python 3.13, FastAPI, uv, Ruff, pytest | Node (las buenas librerías de conversión de PDF son de Python) |
| Comprimir | Ghostscript, con pikepdf para validar | Solo qpdf (apenas reduce imágenes) |
| Markdown Rápido | PyMuPDF4LLM 2.2 con la maquetación de PyMuPDF (onnxruntime) ([decisión 0008](decisiones/0008-pdf-a-markdown-con-pymupdf4llm-dentro-del-proceso-aislado.md)) | Docling y Marker en local (pesados y lentos sin GPU); PyMuPDF4LLM 0.2.9 (la línea 1.x de PyMuPDF ya no recibe parches) |
| Vista previa del Markdown | markdown-it con saneado propio y un lector de `.zip` propio con `DecompressionStream` ([decisión 0009](decisiones/0009-vista-previa-con-markdown-it-y-lector-de-zip-propio.md)) | Texto plano (no se ven títulos, tablas ni imágenes); un renderizador propio (CommonMark tiene demasiados casos); una biblioteca de `.zip` (solo hace falta lo que escribe el servidor) |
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
apps/api/src/navaja_api/seguridad/      validación de PDF, errores sin datos, endurecimiento y aislamiento del proceso del trabajo; límites por IP y cupos (tarea 18)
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
