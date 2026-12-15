# 0008. PDF a Markdown con PyMuPDF4LLM 2.2 y su modelo de maquetación, dentro del proceso aislado

Estado: aceptada en la tarea 12 (pull request #20).

## Contexto

El modo Rápido de PDF a Markdown tiene que sacar títulos, listas, tablas sencillas e imágenes en el servidor, sin GPU y sin mandar nada fuera. El plan ya elegía PyMuPDF4LLM (Docling y Marker son pesados y lentos sin GPU).

Al llegar a la tarea, la situación de PyMuPDF era esta:
- Desde PyMuPDF 2.0, el análisis de maquetación va dentro de PyMuPDF (`pymupdf.layout`): una red que corre con onnxruntime y clasifica cada bloque de la página (título, encabezado, lista, tabla, imagen, cabecera, pie...). onnxruntime, numpy y el resto son dependencias obligatorias de PyMuPDF 2.x, se use la maquetación o no.
- La línea 1.x (con PyMuPDF4LLM 0.2.9, sin modelo) ya no recibe parches. MuPDF es un parser en C que lee archivos de desconocidos: quedarse en una versión sin parches no es una opción.

Y el proceso de cada trabajo pone condiciones ([decisión 0006](0006-aislar-los-trabajos-con-landlock-y-seccomp.md)): un solo hilo al aislarse, sin `/proc`, sin sockets, 768 MiB de memoria virtual y la salida a `/dev/null`.

## Decisión

PyMuPDF y PyMuPDF4LLM 2.2 (los dos `>=2.2,<2.3`) y onnxruntime como dependencias directas de la API, con la maquetación activada a propósito (`use_layout(True)`) y sin OCR. Arrastran numpy, protobuf, networkx, psutil, pyyaml, tabulate, flatbuffers y `pymupdf-layout` (en la 2.2 es un paquete vacío de transición que PyMuPDF exige). Unai aprobó las dependencias.

Cómo encaja en el proceso aislado (`herramientas/pdf_a_markdown/rapido.py`):
- **Se importa dentro de `ejecutar`, después de `aislar_proceso`.** Ni la API ni lo que carga el trabajo antes de aislarse importan PyMuPDF, onnxruntime, numpy ni psutil (lo fija `test_el_registro_y_la_api_no_cargan_el_motor`). Al revés que pikepdf, que se carga antes de aislarse: cargarlo antes metería cientos de megas en la API y en cada trabajo, y numpy podría arrancar hilos antes de que el trabajo se encierre.
- **Un solo hilo.** Las variables de OpenMP y OpenBLAS se ponen a 1 antes de importar, y `onnxruntime.InferenceSession` se sustituye en este proceso por una subclase con un hilo, ejecución secuencial, sin espera activa y solo CPU: `pymupdf.layout` crea sus sesiones sin admitir opciones. Cada hilo de más reservaría pila y memoria, que cuentan para el límite de memoria virtual, y competiría por los núcleos con el otro trabajo. Una prueba comprueba en Linux que la conversión deja un solo hilo y no pasa del 85 % del límite de memoria.
- **Sin abrir Landlock ni seccomp.** psutil y cpuinfo siguen funcionando sin `/proc`, y el motor no necesita sockets ni ninguna otra ruta. Si una versión nueva los necesitara, habría que revisar el aislamiento con su prueba, no abrirlo sin más.
- **Telemetría de onnxruntime apagada.** En Linux, onnxruntime 1.32 trae la telemetría de Microsoft (1DS). Al crear su entorno escribía un identificador del equipo en `$HOME/Microsoft/DeveloperTools/.onnxruntime`, una base de datos de eventos y un archivo `.ses` dentro de la carpeta del trabajo, e intentaba subirlos por HTTPS (en el trabajo no puede: no tiene sockets). Los eventos son de onnxruntime (versión, equipo, sesiones del modelo), no del PDF, pero no deben existir. Se apaga dos veces: `ORT_DISABLE_TELEMETRY=1` antes de importar y `disable_telemetry_events()` después. Además, la conversión corre con `HOME`, las carpetas XDG y el directorio actual en una carpeta propia (`.motor`) dentro de la del trabajo, que se borra al terminar: si alguna biblioteca escribe algo, no queda.
- **Sin mensajes.** Los avisos y errores de MuPDF y los `print` de PyMuPDF4LLM se tiran: pueden llevar trozos del contenido.
- **Se tocan dos funciones internas de PyMuPDF4LLM** (`table_to_markdown` y `code_block_to_md`), solo en este proceso, para marcar en origen lo que genera la herramienta y poder neutralizar todo lo demás (ver «PDF a Markdown en el servidor» en `docs/arquitectura.md`).

## Alternativas descartadas

- **PyMuPDF 1.x con PyMuPDF4LLM 0.2.9.** Más ligero y sin modelo, pero sin parches de seguridad en el parser que lee los PDF.
- **PyMuPDF 2.x con la maquetación apagada.** onnxruntime se instala igualmente, porque es dependencia de PyMuPDF 2.x: no ahorra peso y se pierde la clasificación de bloques de la que salen los títulos, las listas, las tablas y las cabeceras.
- **Cargar el motor antes de aislarse, como pikepdf.** Hilos antes de `aislar_proceso` (el trabajo fallaría) y más memoria en cada proceso, también en los de otras herramientas.
- **Dejar la telemetría y confiar en que el trabajo no tiene sockets.** No sale nada hoy, pero quedaban archivos que nadie ha pedido junto al resultado, y la promesa es que el servidor solo llama a un tercero en el modo Preciso y con consentimiento.
- **Dejar que onnxruntime use un hilo por núcleo.** Más rápido en un equipo libre, pero la API tiene 2 núcleos y hasta 2 trabajos a la vez, y cada hilo suma memoria virtual.

## Consecuencias

- La imagen de la API crece unos 200 MB, con más código nativo dentro (onnxruntime, numpy, protobuf). Solo se carga en el proceso del trabajo, ya aislado.
- Es lento sin GPU. Con un hilo, el modelo tarda unos 0,44 s por página en blanco, entre 0,76 y 1,1 s por página densa y hasta 3,8 s en casos raros. Por eso, decisión de Unai con esas medidas, la herramienta admite 150 páginas (no 300) y tiene su propio tiempo máximo, 240 s, que pone en su ficha (`Limites.tiempo_maximo_s`).
- PyMuPDF es AGPL-3.0 (o licencia comercial de Artifex). Navaja ya es `AGPL-3.0-only`, así que encaja, pero el servidor ejecuta ahora código AGPL de terceros para usuarios en red: antes del despliegue la web debe enlazar el código fuente (apuntado en `docs/tareas.md`).
- Las versiones van acotadas a la 2.2.x y Dependabot agrupa PyMuPDF, PyMuPDF4LLM y `pymupdf-layout` en su propio pull request (PyMuPDF4LLM exige la misma versión exacta de PyMuPDF), y onnxruntime en otro: la herramienta usa partes internas de PyMuPDF4LLM y cambia cómo onnxruntime crea sus sesiones. Subir de versión obliga a mirar esas sustituciones; las pruebas de la herramienta fallan si dejan de valer.
- Sin OCR, un PDF escaneado sale con un `.md` casi vacío. El aviso es de la tarea 14.
