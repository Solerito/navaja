# 0005. Trabajos en un proceso aparte, subida en crudo y descarga única

Estado: propuesta en la tarea 09 (pull request en revisión).

## Contexto

Las herramientas de servidor (comprimir, PDF a Markdown y las de la fase 2) procesan archivos de desconocidos con motores escritos en C, como Ghostscript o MuPDF, que han tenido fallos de seguridad. Un PDF hecho a propósito puede colgar el motor, comerse la memoria o, en el peor caso, ejecutar código.

Además:
- La interfaz promete que el archivo y el resultado «se borran al descargarlo o, como mucho, a los 15 minutos». Tiene que ser verdad siempre, no solo cuando todo va bien.
- Los trabajos viven en un tmpfs de tamaño fijo (`/trabajos`, 512 MB) y `/tmp` es otro tmpfs de solo 16 MB. Lo que acabe fuera de la carpeta del trabajo no lo borra su limpieza.
- No hay base de datos ni Redis: los trabajos son estado en memoria de un solo proceso de la API.

Hay cuatro piezas que, una vez haya herramientas y una web que las use, cuesta cambiar: cómo se ejecuta un trabajo, cómo llega el archivo, cuántas veces se descarga y desde cuándo cuenta su caducidad.

## Decisión

**Cada trabajo, en un proceso nuevo que responde en JSON.**
- Se crea con el contexto `spawn` de `multiprocessing`: un intérprete de Python limpio que no hereda la memoria del servidor, donde están los trozos de las demás subidas en curso.
- El proceso hace su propio grupo (`setsid`), se pone límites (memoria, tamaño de archivo y CPU), se ofrece el primero al OOM killer, se marca como no volcable, vacía su entorno y lleva sus temporales a la carpeta del trabajo. Al pasarse del tiempo, o al terminar, el servidor mata el grupo entero con `killpg`.
- La respuesta vuelve por una tubería como un JSON pequeño (64 KiB como mucho), nunca con pickle. El servidor la vuelve a comprobar con `comprobar_resultado`, como si viniera de un desconocido. Lo que no encaje es `desconocido`.

**La subida es el cuerpo de la petición, sin multipart.**
- `POST /api/trabajos?herramienta=<id>` con el PDF tal cual y `Content-Type: application/pdf`. Las opciones, como objeto JSON en la cabecera `X-Navaja-Opciones`. Un archivo por trabajo.
- El cuerpo se escribe por trozos directamente en la carpeta del trabajo, con un nombre fijo, y se corta en cuanto pasa del tope. Nada pasa por `/tmp`.

**La descarga es única y borra.**
- La primera petición del resultado marca el trabajo como descargado: cualquier otra, también una en paralelo, recibe `trabajo-no-encontrado`.
- Sin `Range`, y la carpeta se borra al acabar la respuesta, también si el cliente la corta.

**La caducidad cuenta desde la subida, con un tope de 15 minutos.**
- `NAVAJA_CADUCIDAD_S` (870 s por defecto) cuenta desde que empieza la subida, esté el trabajo como esté. Si se está procesando, se mata.
- La limpieza pasa cada 30 segundos, y la API no arranca si la caducidad más ese intervalo pasan de 15 minutos. La promesa de la interfaz queda fijada en la configuración, no en la buena voluntad de quien la cambie.

## Alternativas descartadas

- **Ejecutar las herramientas en el propio proceso del servidor (hilos o asyncio)**: no se puede matar un hilo atascado dentro de una librería en C, un fallo del motor tumba el servidor entero y no hay forma de limitar la memoria de un solo trabajo.
- **`fork`, el contexto por defecto en Linux con Python 3.13**: el hijo nacería con una copia de la memoria del servidor, incluidas las subidas de otras personas. Además, `fork` con hilos en marcha (los hay: las esperas van en hilos) puede dejar cerrojos bloqueados en el hijo.
- **`ProcessPoolExecutor` o `multiprocessing.Pool`**: devuelven el resultado con pickle, que desde un proceso que ha leído un PDF hostil permite ejecutar código en el servidor al deserializar. También reutilizan procesos entre trabajos (uno podría dejar algo para el siguiente) y no dejan matar un trabajo con todo su grupo sin romper el pool.
- **`multipart/form-data` con `UploadFile` de Starlette**: guarda en `/tmp` lo que pase de 1 MB, fuera de la carpeta del trabajo y del presupuesto de bytes, en un tmpfs de 16 MB. Además necesita `python-multipart`, otra dependencia y otro analizador de datos de desconocidos.
- **Multipart con `TMPDIR` dentro de `/trabajos`**: arregla el sitio, pero no el analizador ni que el temporal quede fuera de la carpeta de su trabajo hasta copiarlo.
- **Permitir varias descargas hasta que caduque**: más cómodo si la descarga falla, pero el resultado seguiría en el servidor después de descargarlo y la etiqueta dejaría de ser cierta.
- **Descargas por trozos (`Range`) o reanudables**: el primer trozo gastaría la única descarga.
- **Contar la caducidad desde que el trabajo termina**: el tiempo total en el servidor dependería de la cola y del procesado, y no se podría prometer ningún máximo.

## Consecuencias

- Cada trabajo paga el arranque de un intérprete de Python nuevo. Para trabajos de segundos o minutos, se acepta.
- Lo que va del servidor al proceso (la función y sus argumentos) sí viaja con pickle: son datos del propio servidor. Lo que vuelve, nunca.
- El proceso es `daemon=True`, y un proceso así no puede crear procesos de `multiprocessing`. OCRmyPDF (fase 2) tendrá que lanzarse con `subprocess`.
- Los límites solo se aplican en Linux, y aún no se han comprobado dentro del contenedor.
- El proceso aparte limita lo que puede gastar un trabajo, pero no lo aísla de los demás: todos corren con el mismo usuario. El aislamiento se añadió en la tarea 10, antes de exponer Ghostscript: Landlock, seccomp y subreaper, y el servidor mata a los descendientes del proceso antes que al grupo ([decisión 0006](0006-aislar-los-trabajos-con-landlock-y-seccomp.md)).
- Si la descarga se corta, el resultado se pierde y hay que volver a subir el archivo. La web debe explicarlo (`trabajo-no-encontrado`).
- Caddy no puede tener tiempos máximos de lectura ni de escritura, porque cortarían una descarga lenta y la gastarían. La subida lenta la corta la API (`NAVAJA_TIEMPO_SUBIDA_S`).
- Un trabajo lleva un solo archivo. Una herramienta de servidor que necesite varios obliga a cambiar la ruta y a revisar esta decisión.
- Con una cola larga, un trabajo puede caducar antes de ejecutarse: con los valores por defecto, 10 trabajos de 2 minutos suman más que los 870 s. La web ya usa el cliente y dice «En cola, esperando turno…» mientras espera, pero si el trabajo caduca solo ve `trabajo-no-encontrado`. Está apuntado en `docs/tareas.md`.
- Reiniciar la API pierde todos los trabajos en curso: al arrancar se vacía la carpeta.
