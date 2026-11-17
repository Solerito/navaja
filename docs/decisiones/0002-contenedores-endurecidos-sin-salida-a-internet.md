# 0002. Contenedores endurecidos y sin salida a internet

Estado: propuesta en la tarea 05 (pull request en revisión).

## Contexto

Navaja es una web pública que procesa archivos de desconocidos en un único servidor propio. Un PDF malicioso puede aprovechar un fallo de Ghostscript, PyMuPDF o cualquier otra librería. Si eso ocurre, el daño debe quedarse dentro del contenedor: que no pueda sacar los archivos de otros usuarios, llegar a otros equipos de la red local, llenar el disco ni dejar en él restos de lo procesado.

## Decisión

Los tres contenedores (`proxy`, `web`, `api`) comparten en `infra/compose.yaml` el mismo bloque de endurecimiento:
- Usuario sin privilegios en los tres: `node` en la web, `navaja` en la API y `nobody` en Caddy, cuya imagen corre como root por defecto. En las imágenes de web y API los archivos son de root: el proceso los lee, pero no puede cambiarlos.
- Disco de solo lectura. Lo que haya que escribir va a un tmpfs con tamaño fijo, en memoria y dentro del límite del contenedor.
- Sin capacidades (`cap_drop: [ALL]`) y sin poder ganar privilegios (`no-new-privileges`). Caddy escucha en el puerto 8080 para no necesitar ninguna.
- Sin swap (`memswap_limit` igual a `mem_limit`) y sin volcados de memoria (`ulimits core: 0`): lo que hay en memoria no acaba en el disco.
- Tope de 256 procesos, un init mínimo como PID 1 y registros rotados (3 archivos de 10 MB).
- Una red `interna` con `internal: true`: los contenedores solo se ven entre ellos y ninguno sale a internet. El proxy se une además a la red de entrada: en local, una red desde la que publica `127.0.0.1:8080`; en producción, la red del túnel, creada fuera del proyecto. En producción no se publica ningún puerto.

`apps/web/src/infraestructura.test.ts` y `apps/api/tests/test_imagen.py` comprueban estas propiedades sin necesidad de Docker.

## Alternativas descartadas

- **La red por defecto de Compose**: más sencilla, pero con salida a internet desde los tres contenedores. Un contenedor comprometido podría enviar fuera los archivos o atacar otros equipos de la red.
- **Publicar puertos en el servidor y protegerlos con el cortafuegos**: Docker publica los puertos por su cuenta, saltándose reglas del cortafuegos del sistema. Entrar solo por el túnel evita depender de eso.
- **Las imágenes tal como vienen**: la de Caddy corre como root y todas tienen el disco escribible.
- **Un volumen en disco para los trabajos**: los archivos de los usuarios quedarían en el disco del servidor y sobrevivirían a un reinicio.

## Consecuencias

- El modo Preciso necesitará una red de salida solo para la API, sin quitar `internal` a la red interna (tarea 16).
- Cualquier sitio nuevo donde un servicio necesite escribir exige su tmpfs en compose; sin él, la escritura falla.
- El tmpfs resta memoria: de los 2 GB de la API, 512 MB son para `/trabajos`. Y `/tmp` es pequeño (16 MB), lo que obliga a que las subidas vayan directas a la carpeta del trabajo (tarea 09).
- Las comprobaciones de salud usan lo que ya trae cada imagen: `curl` en Caddy, `fetch` de Node en la web y `urllib` de Python en la API.
- Que no haya swap depende del kernel del servidor: si no cuenta la swap, Docker ignora `memswap_limit`. Se comprueba al desplegar (tarea 21).
- Nada de esto se ha probado aún con Docker de verdad: en el equipo de desarrollo no hay Docker. Queda como condición para cerrar la fase 0.
