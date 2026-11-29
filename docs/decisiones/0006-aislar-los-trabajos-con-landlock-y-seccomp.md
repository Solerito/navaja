# 0006. Aislar cada trabajo con Landlock, seccomp y subreaper

Estado: aceptada en la tarea 10 (pull request #6); desde el 2026-11-29 exige ABI 6 y el filtro de seccomp.

## Contexto

Con la tarea 10 llega la primera herramienta real de servidor: `comprimir`, que pasa PDF de desconocidos por Ghostscript, un motor en C con un historial de fallos de seguridad. La [decisión 0005](0005-trabajos-en-proceso-aparte-y-descarga-unica.md) ya pone cada trabajo en un proceso aparte con límites de memoria, CPU y tamaño de archivo, pero ese proceso corre con el mismo usuario que el servidor y que los demás trabajos. Un PDF que explotara un fallo del motor podría:
- leer las carpetas de otros trabajos y copiarlas a su resultado;
- vigilar la carpeta de trabajos y conocer los id de los demás, que son la única llave de cada resultado;
- conectarse a la API o mandarle señales;
- lanzar un proceso que haga `setsid()` y escape del `killpg` con el que el servidor limpia el trabajo.

La promesa de privacidad («el archivo y el resultado se borran al descargarlo o, como mucho, a los 15 minutos», y nadie más los ve) depende de que un trabajo no alcance a los otros. Por eso la decisión 0005 dejó el aislamiento como requisito previo de esta tarea.

Lo que limita las opciones: la API corre en un contenedor sin capacidades (`cap_drop: [ALL]`), con `no-new-privileges`, disco de solo lectura y sin salida a internet ([decisión 0002](0002-contenedores-endurecidos-sin-salida-a-internet.md)), y no hay dependencias nuevas sin preguntar.

## Decisión

Justo antes de ejecutar la herramienta, el proceso del trabajo se encierra a sí mismo (`seguridad/aislamiento.py`, con `ctypes` y llamadas al sistema, sin dependencias). Todo se hereda en los programas que lance, como Ghostscript.

**Landlock.** Solo lee y escribe en su carpeta (sin ejecutar lo que escriba ahí) y solo lee y ejecuta Python, el paquete y una lista cerrada de rutas del sistema (`/usr`, el cargador de bibliotecas, fuentes y configuración de Ghostscript, `/dev/null`). Nada de `/proc`, donde se verían las órdenes de los demás trabajos con la ruta de su carpeta. La ABI 6 (kernel 6.12) es obligatoria, y con ella todo lo de las anteriores:
- ABI 4: sin conectarse ni escuchar por TCP.
- ABI 6: sin mandar señales ni conectarse a sockets abstractos fuera de su trabajo. Los sockets abstractos los cierra en la práctica seccomp (sin `socket` ni `socketpair` no se puede crear ninguno); el alcance de Landlock es una segunda capa, sin prueba propia.

Solo si se arranca a propósito con `NAVAJA_PERMITIR_SIN_LANDLOCK=1` (ver «Fallar cerrado») se usa la ABI que haya, aunque sea menor, o ninguna.

**seccomp**, que devuelve EPERM en:
- `setsid` y `setpgid`: nada sale del grupo de procesos del trabajo, así que `killpg` lo alcanza todo aunque el proceso del trabajo haya muerto antes.
- `inotify_*` y `fanotify_*`: no puede ver cómo se crean las carpetas de otros trabajos.
- `socket` y `socketpair`: Landlock solo limita TCP; sin esto quedarían UDP y los sockets UNIX con ruta.
- `io_uring_setup`: permitiría crear sockets sin pasar por `socket`.

Ni Python ni Ghostscript necesitan nada de eso en un trabajo. Los números de cada llamada están comprobados para x86_64 y aarch64; en otra arquitectura no hay filtro y la API no arranca (ver «Fallar cerrado»).

**Subreaper** (`PR_SET_CHILD_SUBREAPER`). Los descendientes huérfanos quedan colgando del proceso del trabajo. Tras responder, ese proceso espera a que el servidor lo mate, y el servidor mata antes a todos sus descendientes buscándolos en `/proc`.

Además, el proceso cierra al arrancar todo descriptor heredado salvo la tubería de respuesta y la entrada y salida estándar: con `spawn` heredaba la tubería del resource tracker de multiprocessing, que corre sin encierro.

**Fallar cerrado.** En Linux, si el kernel no tiene Landlock, lo tiene con una ABI menor que 6 o no hay filtro de seccomp para la arquitectura, la API no arranca (la ABI 6 y el filtro se exigen desde el 2026-11-29: con una ABI anterior, un trabajo podría mandar señales al servidor, que corre con el mismo usuario, y sin el filtro podría abrir sockets y salir de su grupo de procesos). Cada trabajo lo vuelve a comprobar antes de aislarse y, si falta algo, falla sin ejecutar nada. Para arrancar igualmente hay que poner a propósito `NAVAJA_PERMITIR_SIN_LANDLOCK=1`, que no está en ningún compose (lo comprueba `infraestructura.test.ts`). Tampoco arranca si la carpeta de trabajos cae dentro de una ruta que los trabajos pueden leer. Si algo del encierro falla dentro de un trabajo, el trabajo falla: mejor que correr sin aislar.

**Registrar lo que hay.** Al arrancar, la API escribe siempre la ABI de Landlock en una línea fija («Landlock: ABI N.») y, si se arranca con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`, avisa de lo que falta: sin red con ABI menor que 4, sin señales con ABI menor que 6 y sin filtro de seccomp en una arquitectura desconocida. Hace falta un kernel 6.12 o posterior (ABI 6) en x86_64 o aarch64; si no, la API no arranca, salvo con esa variable.

## Alternativas descartadas

- **No aislar más allá del proceso aparte.** Es lo que había tras la tarea 09. Deja abiertas todas las vías del contexto, y la privacidad de cada persona dependería de que Ghostscript no tenga fallos.
- **Un usuario del sistema por trabajo.** Cambiar de usuario exige capacidades (`CAP_SETUID` y `CAP_SETGID`) o un programa setuid, y el contenedor no tiene ninguna capacidad y lleva `no-new-privileges`. Habría que devolverle privilegios al contenedor más expuesto. Tampoco resuelve por sí solo la red ni el escape del grupo de procesos.
- **Un contenedor por trabajo.** La API tendría que manejar Docker, y darle el socket de Docker equivale a darle el control del servidor entero al contenedor que recibe los archivos de desconocidos. Además, cada trabajo pagaría el arranque de un contenedor.
- **nsjail o bubblewrap.** Aíslan con espacios de nombres (namespaces), que dentro de un contenedor sin capacidades no se pueden crear sin aflojar su endurecimiento. Son además programas nuevos en la imagen, fuera del plan. Landlock y seccomp, en cambio, los puede poner un proceso sin privilegios sobre sí mismo.
- **Bibliotecas de Python para Landlock o seccomp (por ejemplo, las de libseccomp).** Serían dependencias nuevas para unas pocas llamadas al sistema que con `ctypes` se escriben y se prueban en el propio repo.
- **Seguir sin Landlock si el kernel no lo tiene, solo con un aviso.** Más cómodo al desplegar, pero el servidor podría acabar en producción sin aislamiento sin que nadie lea el aviso. Como aún no se sabe qué kernel tendrá el servidor, se prefiere que quien despliega decida a sabiendas.

## Consecuencias

- La API necesita Linux con Landlock ABI 6 o posterior (kernel 6.12) en x86_64 o aarch64 para arrancar (salvo la variable). Las pruebas de la API en Linux, también. En Windows y macOS no se aplica nada de esto: allí la API es solo para desarrollo.
- Desde el 2026-11-29 se exige la ABI 6: con una menor, un trabajo aún podría mandar señales a procesos del mismo usuario, también al servidor, y con una menor que 4, abrir conexiones TCP. Solo pasa si se arranca a propósito con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`, y entonces la API lo avisa.
- Si el runtime de contenedores bloqueara las llamadas de Landlock, la API no arrancaría. Se ve en el job Contenedores de la CI, que comprime un PDF de punta a punta a través del proxy.
- Landlock y seccomp solo encierran al hilo que los pone (y lo que lance después). Por eso el proceso del trabajo debe tener un solo hilo al aislarse; si no, el trabajo falla.
- Una herramienta nueva que necesite otra ruta del sistema, sockets o alguna de las llamadas prohibidas obliga a revisar la lista de rutas o el filtro, con su prueba. La IA del modo Preciso (tarea 16) se llamará desde el proceso principal de la API, nunca desde el del trabajo.
- Las pruebas de Landlock, seccomp y los nietos solo corren en Linux. Una vía que siga abierta se marca con `xfail(strict=True)`.
- Entre leer `/proc` y matar a un descendiente, su PID podría reutilizarse. `pidfd_open` lo cerraría del todo; está apuntado como opcional.
