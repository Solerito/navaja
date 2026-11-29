# 0004. Unir PDF con `@cantoo/pdf-lib`

Estado: propuesta en la tarea 07 (pull request en revisión).

## Contexto

La herramienta «Unir PDF» se ejecuta entera en el navegador, dentro de un Web Worker. El plan (`docs/arquitectura.md`) dejaba abierta la biblioteca: `pdf-lib` o su bifurcación `@cantoo/pdf-lib`, a decidir con una prueba.

- `pdf-lib` 1.17.1 es la original. Su última versión es de noviembre de 2021: lleva cinco años sin cambios.
- `@cantoo/pdf-lib` 2.11.1 (septiembre de 2026) es una bifurcación mantenida con la misma API. Entre otras cosas, añade lectura y escritura de PDF cifrados.

Las dos tienen licencia MIT.

## La prueba

Un script aparte (fuera del repo, con las dos bibliotecas instaladas en una carpeta temporal) unió con cada una PDF de distintas estructuras y comprobó cada resultado con pdf.js, un lector independiente: número de páginas y texto de cada página, para ver el orden.

| Entrada | `pdf-lib` | `@cantoo/pdf-lib` |
|---|---|---|
| PDF 1.4 con tabla xref clásica, escrito a mano | bien | bien |
| PDF 1.5 escrito a mano con los objetos en un *object stream* y *xref stream* comprimido con predictor PNG (como Acrobat y otros) | bien | bien |
| PDF con una revisión incremental (`/Prev`) que cambia el contenido de la página | bien (sale la versión nueva) | bien (sale la versión nueva) |
| PDF con todos los offsets de la tabla xref mal | bien | bien |
| PDF generado por la propia biblioteca (object streams por defecto) | bien | bien |
| Los cinco anteriores juntos | 6 páginas en orden | 6 páginas en orden |
| Cifrado solo con contraseña de propietario (se abre sin pedir nada), en RC4-128, AES-128 y AES-256 | lo rechaza; con `ignoreEncryption` sale una página **en blanco**, sin error | lo abre con `password: ""` y el texto sale bien |
| Cifrado con contraseña para abrirlo | lo rechaza | lo rechaza con un error propio (`NEEDS PASSWORD`) |
| 3 PDF de 200 páginas | 700 ms, 112 KB | 915 ms, 222 KB |

Tamaño de la biblioteca (versión ESM minificada): `pdf-lib` 511 KB (201 KB con gzip); `@cantoo/pdf-lib` 600 KB (246 KB con gzip).

## Decisión

Se usa `@cantoo/pdf-lib` 2.11.1, con la versión exacta en `package.json`.

- Con los PDF normales las dos hacen lo mismo. La diferencia está en los cifrados. Muchos PDF que se abren sin contraseña llevan restricciones de propietario (extractos, documentos de la administración…). `pdf-lib` no puede con ellos, y con `ignoreEncryption` devuelve páginas en blanco sin avisar, que es lo peor que puede hacer una herramienta. `@cantoo/pdf-lib` los lee, y distingue el caso «hace falta contraseña», que la tarea 08 necesita para decir «PDF protegido».
- Está mantenida: si aparece un fallo de lectura o de seguridad, hay a quién reportarlo y una versión nueva que instalar. `pdf-lib` no va a cambiar.
- Solo se carga cuando alguien une: la usa el motor, que solo se carga dentro del worker (o con `import()` donde no hay worker), así que no llega a ninguna página.

PDF cifrados (desde la tarea 08):
- **Solo con contraseña de propietario** (se abren sin pedir nada, pero con restricciones de imprimir, copiar o modificar): **se unen**, y el resultado sale **sin cifrar**. Motivos: quien los sube ya puede abrirlos y leerlos en cualquier lector, porque la contraseña de propietario no protege el acceso, solo pide al lector que respete esas restricciones; negarse a unirlos dejaría fuera muchos documentos corrientes (extractos, documentos de la administración). Sale sin cifrar porque el resultado mezcla documentos con permisos distintos (¿cuáles se le pondrían?), esas restricciones no protegen nada que un lector no pueda saltarse, y Navaja no se inventa una contraseña de propietario que nadie conoce. La interfaz lo dice en la descripción de unir: «Si algún PDF tiene restricciones para imprimir o copiar, el resultado sale sin ellas». El motor los abre con `password: ""`, y las pruebas comprueban con pdf.js que el texto sale (no páginas en blanco) con RC4-40, RC4-128, AES-128 y AES-256.
- **Con contraseña para abrirlos**: fallan con `pdf-protegido`, y la interfaz dice qué archivo es y que hay que guardar una copia sin contraseña. Navaja no pide contraseñas.
- **Cómo se distingue protegido de dañado** (`apps/web/src/herramientas/unir/abrir.ts`): por la estructura, no por el mensaje de error de la biblioteca. Primero se lee sin descifrar: si falla, el archivo está dañado (`pdf-danado`). Si se lee y no está cifrado, ya es el documento (los PDF normales se siguen leyendo una sola vez). Si está cifrado, se suelta esa primera lectura y se vuelve a leer con la contraseña vacía; si eso falla, está protegido. Un PDF de propietario que se descifra bien pero tiene el árbol de páginas roto es `pdf-danado`.
- **Qué cuenta como cifrado.** Solo un `/Encrypt` que es un diccionario: `/Encrypt 5` o `/Encrypt []` no cifran nada y se abren tal cual, como en pdf.js. Y vale el del trailer al que apunta el último `startxref` (la revisión más reciente, como en pdf.js): pdf-lib se queda con el último `/Encrypt` que lee aunque una revisión posterior lo haya quitado, y «descifraría» objetos que ya están en claro. Si ese trailer está completo (tiene `/Root`) y no trae `/Encrypt`, se abre sin descifrar. Si no se encuentra o está incompleto (el trailer final de un PDF linealizado solo trae `/Size`), vale lo que lee pdf-lib.
- **Antes de descifrar se revisa el `/Encrypt`.** Si está incompleto (sin `/O`, `/U`, `/P`…) o usa una `/V`, una `/R`, un `/Length` o un `/CFM` que no existen, es `pdf-danado`: no se arregla con una contraseña (un lector tampoco suele abrirlo) y el consejo de guardarlo de nuevo puede servir. Otro manejador que no sea `/Standard` (por ejemplo, con certificado, `/Adobe.PubSec`) es `pdf-protegido`: no se puede abrir sin algo que el usuario tiene que quitar. También lo es un cifrado V4 o V5 cuyos `/StmF` y `/StrF` cifran distinto: pdf-lib descifra los streams con el filtro de las cadenas y las páginas saldrían en blanco sin avisar; mejor un error claro hasta que se arregle en la biblioteca.
- **Sin `/ID`** (la especificación lo exige, pero hay programas que no lo ponen), pdf-lib no puede descifrar. Se le añade al final un trailer con un `/ID` vacío, que es lo que hace pdf.js. Si la clave no es la buena, la comprobación de la contraseña vacía falla y no se abre (nunca sale basura): entonces es `pdf-danado`, porque guardarlo de nuevo le pone un `/ID`. Solo en este caso se copian los bytes del archivo.

Lo que añade el motor (`apps/web/src/herramientas/unir/motor.ts`) a lo que hace la biblioteca:
- **A quién se culpa de un fallo.** Lo que falla al abrir un archivo, contar sus páginas, recorrer su árbol o copiarlas es de ese archivo: `pdf-danado` con su posición (salvo que ya sea `pdf-protegido`, de páginas o de memoria). Lo que falla después, al limpiar las páginas ya copiadas o al rehacer los formularios, trabaja con lo que pdf-lib ya ha leído: es un fallo de Navaja y sale como `desconocido`, sin señalar ningún archivo. Si ningún archivo tiene páginas, `sin-paginas`.
- **Nunca un resultado incompleto.** pdf-lib se salta en silencio lo que no entiende: una hoja del árbol sin `/Type /Page`, un `/Kids` que apunta a un objeto que no está o las páginas de un archivo cortado a medias. El motor recorre el árbol por su cuenta (como pdf.js, cuenta como página todo nodo sin `/Kids`), y si no ve las mismas páginas que pdf-lib, falla. `throwOnInvalidObject` no sirve aquí: esos casos no son objetos mal escritos, sino objetos que faltan. Ese recorrido va antes de `getPageCount()` y se para en cuanto pasa de las páginas que quedan del total: pdf-lib recorre el árbol entero y crea un objeto por cada hoja, también si es la misma repetida, y un PDF de 2 KB con un nodo repetido en cada nivel le haría crear billones.
- **Formularios.** Copiar páginas copia los widgets y sus campos, pero no el `/AcroForm` del catálogo, y sin él los campos se ven pero no se pueden rellenar. El motor lo rehace: los campos raíz de cada original van a `/Fields`; si un nombre ya lo usaba un archivo anterior, se renombra (`nombre_2`), porque dos campos con el mismo nombre compartirían valor; el `/DA` de cada original pasa a sus campos que no tengan uno y las fuentes de los `/DR` se suman (si dos se llaman igual, gana la primera). No se copian `SigFlags`: una firma deja de ser válida al unir. Si algún original tenía una firma de verdad (con el mismo criterio que `comprimir` en el servidor: un campo `/Sig` con `/V`, un `/Perms` con `/DocMDP` o `/UR3`, o el bit AppendOnly de `SigFlags`; con más de 100.000 campos se da por firmado), el resultado lleva el aviso `firma-invalidada`, y la página lo dice antes de unir. Los formularios XFA no se conservan.
- **Privacidad.** No se copian los metadatos del documento (`Info`, XMP) ni se añaden los de pdf-lib. De cada página se quitan `/Metadata`, `/PieceInfo`, `/AA` y `/Thumb`, y de sus anotaciones (y de los campos de los que cuelgan) `/AA` y las acciones `/A` que hacen algo fuera del documento: ejecutar JavaScript, abrir un programa o un archivo (`/Launch`), enviar el formulario (`/SubmitForm`) o importar datos de otro archivo (`/ImportData`), también si van encadenadas con `/Next` detrás de otra. Los enlaces normales (`/URI`, `/GoTo`) se quedan. Al final se borran los objetos a los que ya no llega nada: sin ese paso, un XMP de página quitado se seguía escribiendo como objeto suelto.

Miniaturas con pdf.js: no se le da ninguna URL (`cMapUrl`, `standardFontDataUrl`, `wasmUrl`, `iccUrl`) y va con `useWorkerFetch: false`, así que no pide nada por la red. A cambio, las miniaturas de PDF escaneados con imágenes JPX o JBIG2 pueden salir vacías, porque esos descodificadores son wasm que no se sirven, y algún texto con fuentes no incrustadas puede salir con otra. La unión no se ve afectada: solo es la vista previa.

## Alternativas descartadas

- **`pdf-lib`**: une bien los PDF sin cifrar, pero está abandonada y con los cifrados de propietario falla o, peor, devuelve páginas en blanco.
- **pdf.js para unir**: solo lee y pinta; no escribe PDF.
- **Ghostscript o qpdf en WebAssembly**: descarga de varios megas y lento en el móvil (ya descartado en `docs/arquitectura.md`).

## Consecuencias

- Es algo más lenta y el resultado pesa más (en la prueba, unos 370 bytes más por página: mete menos objetos en *object streams*). Para el uso previsto (hasta 500 páginas) no se nota.
- Trae más dependencias: `culori`, `fflate`, `node-html-better-parser` y, como dependencia *peer* que npm instala sola, `html-entities` (además de `tslib`, que ya estaba en el proyecto). `culori`, `node-html-better-parser` y `tslib` se piden con rangos abiertos (`>=`), así que su versión la fija solo `package-lock.json`, y Dependabot aún no vigila npm. Solo `fflate` se usa al unir; las otras son para dibujar colores y SVG.
- `pdfjs-dist` (miniaturas) trae como dependencia opcional `@napi-rs/canvas`, un binario nativo para usarlo en Node. En el navegador no se usa y no acaba en la imagen (`.next/standalone` no lo incluye), pero `npm ci` lo descarga en la fase de construcción.
- Si `@cantoo/pdf-lib` dejara de mantenerse, volver a `pdf-lib` es cambiar las importaciones de `apps/web/src/herramientas/unir/`: la API es la misma.
