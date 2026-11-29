# 0004. Unir PDF con `@cantoo/pdf-lib`

Estado: aceptada en la tarea 07 (pull request #11). El trato de los PDF cifrados se cambió el 2026-11-29, en la tarea 08b (ver «PDF cifrados»).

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
| Cifrado solo con contraseña de propietario (se abre sin pedir nada), en RC4-128, AES-128 y AES-256 | lo rechaza; con `ignoreEncryption` sale una página **en blanco**, sin error | lo abre con `password: ""` y el texto sale bien (desde el 2026-11-29 no se usa: se rechazan todos los cifrados) |
| Cifrado con contraseña para abrirlo | lo rechaza | lo rechaza con un error propio (`NEEDS PASSWORD`) |
| 3 PDF de 200 páginas | 700 ms, 112 KB | 915 ms, 222 KB |

Tamaño de la biblioteca (versión ESM minificada): `pdf-lib` 511 KB (201 KB con gzip); `@cantoo/pdf-lib` 600 KB (246 KB con gzip).

## Decisión

Se usa `@cantoo/pdf-lib` 2.11.1, con la versión exacta en `package.json`.

- Con los PDF normales las dos hacen lo mismo. La diferencia estaba en los cifrados: cuando se eligió, la idea era unir los PDF que solo tienen restricciones de propietario (extractos, documentos de la administración…), y `pdf-lib` no puede con ellos (con `ignoreEncryption` devuelve páginas en blanco sin avisar), mientras que `@cantoo/pdf-lib` los lee. Es el contexto de la elección: desde el 2026-11-29 unir rechaza todos los cifrados (ver «PDF cifrados»), así que esa ventaja ya no se usa y la elección se sostiene sobre todo por el punto siguiente.
- Está mantenida: si aparece un fallo de lectura o de seguridad, hay a quién reportarlo y una versión nueva que instalar. `pdf-lib` no va a cambiar.
- Solo se carga cuando alguien une: la usa el motor, que solo se carga dentro del worker (o con `import()` donde no hay worker), así que no llega a ninguna página.

PDF cifrados (revisado el 2026-11-29; antes, en la tarea 08, los que solo tenían contraseña de propietario se abrían con `password: ""` y se unían sin cifrar):
- **Se rechazan todos con `pdf-protegido`**, también los que solo tienen contraseña de propietario (se abren sin pedir nada, pero con restricciones de imprimir, copiar o editar), como en el servidor: ver la [decisión 0007](0007-rechazar-cualquier-pdf-cifrado.md). Motivos: quitar las restricciones tiene que ser un paso que elija el usuario (la herramienta «Proteger o quitar contraseña» de la fase 2), no un efecto de unir; así no se descifra en el navegador con el código JavaScript propio de la biblioteca (el AES-256 de fuera de Node no lo recorrían las pruebas, y con `/StmF` distinto de `/StrF` descifraba mal sin avisar); y la web y el servidor dicen y hacen lo mismo. La interfaz lo dice antes de unir («No admite PDF protegidos con contraseña o con restricciones…») y en el error, que dice qué archivo es y cómo conseguir una copia sin protección. Navaja no pide contraseñas.
- **Cómo se distingue protegido de dañado** (`apps/web/src/herramientas/unir/abrir.ts`): por la estructura, no por el mensaje de error de la biblioteca, y sin intentar descifrar nunca (el PDF se lee con `ignoreEncryption`). Si esa lectura falla, el archivo está dañado (`pdf-danado`). Si se lee y no está cifrado, ya es el documento (los PDF normales se leen una sola vez). Si está cifrado, se mira el `/Encrypt`: si está bien hecho, es `pdf-protegido`. Como en el servidor, el cifrado se mira antes que las páginas: un PDF cifrado con el árbol de páginas roto es `pdf-protegido`.
- **Qué cuenta como cifrado.** Está cifrado si cualquiera de estas vistas ve un `/Encrypt`: el trailer que ha leído pdf-lib (junta todos los trailers y se queda con el último `/Encrypt` que encuentra); el trailer al que apunta el último `startxref`, si se encuentra y tiene `/Root` (el que miran pdf.js y qpdf); y, si ninguno de los dos trae `/Encrypt`, algún objeto con forma de diccionario de cifrado (`/Filter` con un nombre, `/O` y `/U`), para cuando pdf-lib no ve el trailer (un xref stream que no sabe leer, un PDF sin tabla ni trailer que recupera buscando objetos). Una vista nunca sirve para dar por no cifrado lo que otra ve cifrado.
- **Qué no cuenta.** Un `/Encrypt` que apunta a un objeto que no existe, o `null`, no cuenta (salvo que aparezca un objeto con forma de diccionario de cifrado). Uno que existe y no es un diccionario (`/Encrypt 5`, `/Encrypt []`, un stream) es `pdf-danado`, como en el servidor (pdf.js los abre como un PDF normal).
- **Diferencia con el servidor.** Un PDF cifrado al que una revisión posterior le quita el cifrado (un trailer nuevo sin `/Encrypt`, con los objetos reescritos en claro) o que solo tiene un objeto con forma de cifrado sin trailer que lo nombre se rechaza con `pdf-protegido` en unir, aunque pdf.js y qpdf lo lean en claro y el servidor pueda aceptarlo. Son casos raros, y rechazar de más es seguro: lo contrario podría unir páginas ilegibles.
- **Un `/Encrypt` mal hecho es `pdf-danado`.** Si está incompleto (sin `/Filter`, `/O`, `/U`, `/P`…) o usa una `/V`, una `/R`, un `/Length` o un `/CFM` que no existen, no se arregla con una contraseña (un lector tampoco suele abrirlo) y el consejo de guardarlo de nuevo puede servir. Sus entradas se leen siguiendo las referencias, como qpdf (un `/O 8 0 R` vale). Cualquier otro, del manejador estándar o de otro (por ejemplo, con certificado, `/Adobe.PubSec`), es `pdf-protegido`. Si las vistas ven más de un `/Encrypt` (por ejemplo, uno escrito directamente en el trailer, que pdf-lib y el lector del trailer vigente leen por separado), basta con que uno esté mal hecho para que sea `pdf-danado`; si no, `pdf-protegido`.

Lo que añade el motor (`apps/web/src/herramientas/unir/motor.ts`) a lo que hace la biblioteca:
- **A quién se culpa de un fallo.** Lo que falla al abrir un archivo, contar sus páginas, recorrer su árbol o copiarlas es de ese archivo: `pdf-danado` con su posición (salvo que ya sea `pdf-protegido`, de páginas o de memoria). Lo que falla después, al limpiar las páginas ya copiadas o al rehacer los formularios, trabaja con lo que pdf-lib ya ha leído: es un fallo de Navaja y sale como `desconocido`, sin señalar ningún archivo. Si ningún archivo tiene páginas, `sin-paginas`.
- **Nunca un resultado incompleto.** pdf-lib se salta en silencio lo que no entiende: una hoja del árbol sin `/Type /Page`, un `/Kids` que apunta a un objeto que no está o las páginas de un archivo cortado a medias. El motor recorre el árbol por su cuenta (como pdf.js, cuenta como página todo nodo sin `/Kids`), y si no ve las mismas páginas que pdf-lib, falla. `throwOnInvalidObject` no sirve aquí: esos casos no son objetos mal escritos, sino objetos que faltan. Ese recorrido va antes de `getPageCount()` y se para en cuanto pasa de las páginas que quedan del total: pdf-lib recorre el árbol entero y crea un objeto por cada hoja, también si es la misma repetida, y un PDF de 2 KB con un nodo repetido en cada nivel le haría crear billones.
- **Formularios.** Copiar páginas copia los widgets y sus campos, pero no el `/AcroForm` del catálogo, y sin él los campos se ven pero no se pueden rellenar. El motor lo rehace: los campos raíz de cada original van a `/Fields`; si un nombre ya lo usaba un archivo anterior, se renombra (`nombre_2`), porque dos campos con el mismo nombre compartirían valor; el `/DA` de cada original pasa a sus campos que no tengan uno y las fuentes de los `/DR` se suman (si dos se llaman igual, gana la primera). No se copian `SigFlags`: una firma deja de ser válida al unir. Si algún original tenía una firma de verdad (con el mismo criterio que `comprimir` en el servidor: un campo `/Sig` con `/V`, un `/Perms` con `/DocMDP` o `/UR3`, o el bit AppendOnly de `SigFlags`; con más de 100.000 campos se da por firmado), el resultado lleva el aviso `firma-invalidada`, y la página lo dice antes de unir. Los formularios XFA no se conservan.
- **Privacidad.** No se copian los metadatos del documento (`Info`, XMP) ni se añaden los de pdf-lib. De cada página se quitan `/Metadata`, `/PieceInfo`, `/AA` y `/Thumb`, y de sus anotaciones (y de los campos de los que cuelgan) `/AA` y las acciones `/A` que hacen algo fuera del documento: ejecutar JavaScript, abrir un programa o un archivo (`/Launch`), enviar el formulario (`/SubmitForm`) o importar datos de otro archivo (`/ImportData`), también si van encadenadas con `/Next` detrás de otra. Los enlaces normales (`/URI`, `/GoTo`) se quedan. Al final se borran los objetos a los que ya no llega nada: sin ese paso, un XMP de página quitado se seguía escribiendo como objeto suelto.

Miniaturas con pdf.js: no se le da ninguna URL (`cMapUrl`, `standardFontDataUrl`, `wasmUrl`, `iccUrl`) y va con `useWorkerFetch: false`, así que no pide nada por la red. A cambio, las miniaturas de PDF escaneados con imágenes JPX o JBIG2 pueden salir vacías, porque esos descodificadores son wasm que no se sirven, y algún texto con fuentes no incrustadas puede salir con otra. La unión no se ve afectada: solo es la vista previa.

## Alternativas descartadas

- **`pdf-lib`**: une bien los PDF sin cifrar, pero está abandonada y, cuando se eligió, con los cifrados de propietario fallaba o, peor, devolvía páginas en blanco.
- **pdf.js para unir**: solo lee y pinta; no escribe PDF.
- **Ghostscript o qpdf en WebAssembly**: descarga de varios megas y lento en el móvil (ya descartado en `docs/arquitectura.md`).

## Consecuencias

- Es algo más lenta y el resultado pesa más (en la prueba, unos 370 bytes más por página: mete menos objetos en *object streams*). Para el uso previsto (hasta 500 páginas) no se nota.
- Trae más dependencias: `culori`, `fflate`, `node-html-better-parser` y, como dependencia *peer* que npm instala sola, `html-entities` (además de `tslib`, que ya estaba en el proyecto). `culori`, `node-html-better-parser` y `tslib` se piden con rangos abiertos (`>=`), así que su versión la fija solo `package-lock.json`, y Dependabot aún no vigila npm. Solo `fflate` se usa al unir; las otras son para dibujar colores y SVG.
- `pdfjs-dist` (miniaturas) trae como dependencia opcional `@napi-rs/canvas`, un binario nativo para usarlo en Node. En el navegador no se usa y no acaba en la imagen (`.next/standalone` no lo incluye), pero `npm ci` lo descarga en la fase de construcción.
- Si `@cantoo/pdf-lib` dejara de mantenerse, volver a `pdf-lib` es cambiar las importaciones de `apps/web/src/herramientas/unir/`: la API es la misma.
