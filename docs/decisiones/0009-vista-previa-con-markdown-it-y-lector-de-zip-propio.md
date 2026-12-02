# 0009. Vista previa de PDF a Markdown con markdown-it y un lector de .zip propio

Estado: aceptada en la tarea 13 (pull request #33).

## Contexto

La tarea 13 pide una vista previa del resultado de PDF a Markdown y un botón para copiarlo, debajo de la descarga. Condiciones:
- **El resultado se descarga una sola vez** ([decisión 0005](0005-trabajos-en-proceso-aparte-y-descarga-unica.md)). La vista previa tiene que leer el mismo `Blob` que ya tiene la web, sin volver a pedir nada al servidor.
- **El resultado es un `.md` o un `.zip`** con `documento.md` y la carpeta `imagenes-<id>/`. Para ver las imágenes hay que abrir el `.zip` en el navegador.
- **Es texto de un PDF ajeno.** El servidor ya lo neutraliza, pero la vista previa lo pinta como HTML dentro de la web: tiene que sanearlo por su cuenta y no cargar nada de la red (ni una imagen remota).
- **No debe pesar en las demás páginas.** El registro llega a todas las páginas, a la página de servidor y a `proxy.ts`.
- **Hace falta Markdown de verdad:** títulos, listas, énfasis, tablas, código y las dos formas de enlazar imágenes (`![](ruta)` y `![[ruta]]`).

## Decisión

**markdown-it 15.0.3**, dependencia nueva aprobada por Unai el 2026-12-02. Trae linkify-it, mdurl, punycode.js, uc.micro, entities y argparse (este solo para su línea de órdenes, que no se usa). Se configura en `herramientas/pdf-a-markdown/pintar.ts`:
- `html: false`: el HTML del texto sale como texto. Una regla propia vuelve a convertir en etiquetas solo `<br>`, `<sup>`, `<u>` y `<mark>` sin atributos (las que genera PyMuPDF4LLM), escritas desde una lista fija y cerradas al acabar cada bloque si quedan abiertas.
- Imágenes, con las dos formas, solo si la ruta cumple `^imagenes-[a-z0-9]{6}/imagen-\d{3}\.(png|jpg)$` y está en el `.zip`: se pintan con su URL `blob:`. Cualquier otra sale como texto, así que nunca hay un `<img>` que haga una petición.
- Enlaces, también los automáticos de `linkify`, solo `http` y `https`, en otra pestaña y con `rel="noopener noreferrer nofollow"`. Los demás quedan como texto.
- Código como texto plano: sin resaltado, sin clase de lenguaje, sin mermaid ni fórmulas.
- Se pintan como mucho 200.000 caracteres; el aviso lo dice, y la descarga y «Copiar Markdown» llevan el documento entero.

**Un lector de `.zip` propio** (`leer-resultado.ts`), que solo acepta lo que escribe el servidor con `zipfile` de Python: sin zip64, sin cifrar, en un solo disco, con entradas guardadas tal cual o con deflate. Cada entrada se coteja con su cabecera local, dos entradas no pueden compartir bytes y solo valen `documento.md` y las rutas de imagen de arriba. Mira los topes del servidor antes de descomprimir (`.md` de 16 MiB, 200 imágenes, 50 MiB entre todo), descomprime con `DecompressionStream("deflate-raw")` del navegador sin pasar del tamaño que declara la entrada y comprueba el CRC-32. Si algo no cuadra, la vista previa dice que no se puede mostrar y la descarga sigue igual. Cada 1 MiB cede el hilo para que la página siga respondiendo en un móvil.

**Carga diferida.** El contrato de la web tiene un componente opcional, `VistaResultado`, que el flujo pinta debajo de la descarga. El de PDF a Markdown se carga con `lazy()` desde un módulo frontera con `"use client"` (`vista.ts`, como `unir/lista.ts`), y markdown-it solo con `import()` desde la vista. Comprobado en el build: el trozo de markdown-it no aparece en ninguna página.

**La CSP de la web, en Caddy:** `img-src 'self' blob:` permite las imágenes de la vista previa (y las miniaturas de unir) y no las de otro dominio ni las `data:`. Va junto a otras directivas que no chocan con Next (ver «Delante, Caddy» en `docs/arquitectura.md`). El resto de la CSP es de la tarea 18.

## Alternativas descartadas

- **Texto plano en un `<pre>`.** Seguro y sin dependencias, pero no sirve como vista previa: no se ven los títulos, las tablas ni las imágenes, que es justo lo que se quiere comprobar antes de llevar el archivo a Obsidian.
- **Un renderizador de Markdown propio.** Sin dependencia nueva, pero CommonMark tiene muchos casos difíciles (énfasis, listas anidadas, tablas, escapes) y equivocarse en uno es pintar mal un documento. markdown-it los resuelve, da los tokens antes de pintar (ahí se sanea) y deja añadir reglas como `![[ruta]]`.
- **Una biblioteca de `.zip`.** Otra dependencia para leer un formato con muchas variantes (zip64, cifrado, varios discos) cuando solo hace falta lo que escribe el servidor. El lector propio rechaza todo lo demás, y `DecompressionStream` ya viene en el navegador.
- **Pedir al servidor el `.md` y las imágenes por separado.** Gastaría la descarga única o exigiría guardar el resultado más tiempo en el servidor. La web ya tiene el archivo.
- **Imágenes como URL `data:`.** Obligarían a abrir `img-src` a `data:` y meterían cada imagen en base64 dentro del HTML. Las `blob:` se liberan al cerrar la vista.

## Consecuencias

- Una dependencia más en la web, vigilada por Dependabot con las demás. Solo se descarga en la página de PDF a Markdown y al llegar un resultado.
- El lector de `.zip` y el servidor tienen que ir de la mano: si `rapido.py` cambia los topes, el nombre del `.md` o la forma de las rutas, la vista previa deja de mostrar el resultado. Una prueba (`leer-resultado.bordes.test.ts`) lee `rapido.py` y falla si dejan de coincidir.
- Un navegador sin `DecompressionStream` con `deflate-raw` (solo los muy antiguos) no muestra la vista previa de un `.zip`, pero sí la descarga.
- Lo que queda abierto (accesibilidad de las tablas y de los títulos, la lectura en segundo plano, la comprobación a mano de la CSP) está en `docs/tareas.md`.
