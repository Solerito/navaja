# 0007. Rechazar cualquier PDF cifrado, también si solo tiene restricciones

Estado: propuesta en la tarea 11 (pull request #10, en revisión).

## Contexto

Un PDF puede estar cifrado de dos formas:
- con contraseña de apertura: sin ella no se puede leer;
- solo con contraseña de propietario: cualquiera lo abre, pero el archivo pide a los lectores que no dejen imprimir, copiar o editar. qpdf (y con él pikepdf) lo abre sin contraseña.

`comprimir` pasa el PDF por `pdfwrite` de Ghostscript, que lo reescribe entero. Un PDF del segundo tipo saldría sin cifrar y sin sus restricciones, sin que nadie lo haya pedido. Lo mismo pasaría con cualquier herramienta de servidor que reescriba el archivo, y las de Markdown harían justo lo que la restricción de copia intenta impedir.

La validación común de la tarea 11 abre cada PDF con pikepdf antes de ejecutar la herramienta, así que ya sabe si está cifrado.

## Decisión

La validación común rechaza con `pdf-protegido` todo PDF cifrado, con contraseña de apertura o solo con restricciones, antes de que la herramienta lo toque. Vale para todas las herramientas de servidor.

La interfaz lo dice en los dos momentos: la página de `comprimir`, antes de subir («No admite PDF protegidos con contraseña o con restricciones…»), y el mensaje de `pdf-protegido`, que explica cómo conseguir una copia sin protección.

## Alternativas descartadas

- **Quitar las restricciones al reescribir y avisar.** Es lo que haría `pdfwrite` sin más. Pero Navaja acabaría siendo, de hecho, una herramienta para quitar restricciones de PDF ajenos, sin que el usuario lo haya elegido. Si algún día hay una herramienta para eso, debe ser una herramienta aparte que lo diga en su nombre.
- **Volver a cifrar el resultado con las mismas restricciones.** Sin la contraseña de propietario original habría que poner una nueva, y quien protegió el PDF ya no podría quitarle las restricciones a su propio archivo. Además, cada herramienta tendría que saber cifrar su resultado.
- **Pedir la contraseña.** Obliga a mandar una contraseña al servidor y a añadir un paso a la interfaz para un caso poco frecuente. Encaja mejor en la herramienta de quitar contraseña de la fase 2.
- **Decidirlo herramienta por herramienta.** Hoy solo hay una herramienta de servidor, y las previstas (Markdown, OCR, Word, Excel) reescriben o extraen el contenido: todas chocarían con las restricciones. Una regla común es más fácil de explicar y de probar.

## Consecuencias

- Un PDF que solo tiene restricciones, y que el usuario abre sin problema en su lector, se rechaza. Tiene que quitarlas antes con el programa con el que se protegió o pedir una copia sin ellas.
- Un cifrado que qpdf no conoce (por ejemplo, con certificado, `/Adobe.PubSec`) no llega a abrirse y sale como `pdf-danado`, no como `pdf-protegido` (apuntado en `docs/tareas.md`).
- La herramienta de proteger o quitar contraseña de la fase 2 necesita justo PDF cifrados: tendrá que declarar en su ficha que los admite, y la validación común, respetarlo.
