# 0003. Publicar las mismas imágenes que se han comprobado

Estado: propuesta en la tarea 06 (pull request en revisión).

## Contexto

La CI de GitHub Actions publica en GHCR las imágenes que luego descarga el servidor de producción. Lo que llega a producción es lo que salga de esa CI, así que la CI forma parte de la cadena de suministro: una acción de terceros que cambia sin avisar, una imagen base que se vuelve a publicar con la misma etiqueta o una construcción distinta de la que se probó acaban dentro del servidor.

Hay dos riesgos concretos:
- **Que la imagen publicada no sea la probada.** Si se comprueba una construcción y se publica otra, lo que llega a producción nunca ha pasado las comprobaciones.
- **Que algo cambie sin pasar por un pull request.** Una etiqueta (`v4`, `node:24`) puede apuntar a otra cosa mañana sin que cambie nada en el repo.

## Decisión

Un solo workflow, `.github/workflows/ci.yml`:
- El job que publica (`publicar`, solo con push a `main` y después de `web` y `api`) construye las imágenes con `docker compose up --build --wait`, lanza las mismas comprobaciones que el job `contenedores` de los pull requests y, si pasan, renombra esas imágenes locales con `docker tag` y las sube con `docker push`. No vuelve a construir nada.
- Se construye con el constructor que trae Docker, sin buildx aparte ni caché de GitHub Actions.
- La etiqueta es `sha-` y los 7 primeros caracteres del commit, el mismo formato que `NAVAJA_ETIQUETA` en `infra/.env.example`. No hay `latest`: producción siempre dice qué versión ejecuta.
- Las acciones son solo las oficiales (de GitHub, Docker y Astral) y van fijadas por el SHA completo del commit, con la versión en un comentario.
- Las imágenes base de los Dockerfile y la de Caddy en compose van con etiqueta y digest: la etiqueta para leerla, el digest para fijar la imagen exacta.
- Los Dockerfile no llevan `# syntax=`: esa línea descarga al construir una imagen del frontend de BuildKit que no estaría fijada. El que trae Docker ya admite lo que se usa (`RUN --mount`).
- Permisos mínimos: el workflow solo lee el repo, y únicamente `publicar` puede escribir paquetes. El token no llega a ningún otro job.
- Dependabot propone cada semana las versiones nuevas de imágenes y acciones (etiqueta, digest o SHA), con 7 días de espera por si una versión se retira o resulta comprometida. Así nada cambia sin un pull request que pase la CI.

`apps/web/src/infraestructura.test.ts` y `apps/api/tests/test_imagen.py` comprueban todo lo anterior leyendo los archivos, sin Docker.

## Alternativas descartadas

- **`docker/build-push-action` con caché de GitHub Actions (`type=gha`)**: es lo habitual y construye más rápido, pero construye y publica en el mismo paso, en una construcción distinta de la que se ha comprobado. Además, la caché compartida entre ejecuciones es otra vía por la que puede colarse algo no revisado, y suma dos acciones más (la de buildx y la propia build-push) a la cadena. Para dos imágenes pequeñas, la velocidad no compensa.
- **`docker/metadata-action` para las etiquetas**: genera etiquetas y etiquetas OCI a partir del evento, pero para una sola etiqueta fija basta una línea de shell. Una acción más es una dependencia más que vigilar.
- **Fijar las acciones por versión (`@v4`) y las imágenes solo por etiqueta**: más legible, pero quien controla la acción o la imagen puede cambiar lo que hay detrás sin que el repo cambie.
- **Construir en el servidor de producción**: descartado ya en `docs/arquitectura.md`. Lo que se ejecutara allí no habría pasado por las comprobaciones de la CI.

## Consecuencias

- La CI tarda más en `main`: construye sin caché entre ejecuciones. Se acepta a cambio de publicar exactamente lo comprobado.
- Las imágenes se construyen en el runner de GitHub y solo salen para amd64.
- Cada actualización de una acción o una imagen llega como pull request de Dependabot y hay que fusionarla a mano. Si cambia Node, Python o uv en un Dockerfile, hay que cambiar lo mismo en `ci.yml`: las pruebas exigen que coincidan.
- Las pruebas leen `ci.yml` como texto, así que el archivo debe seguir en un YAML sencillo (ver `CLAUDE.md`) y no puede haber otro workflow.
- Los paquetes de GHCR nacen privados. Para que el servidor los descargue sin guardar un secreto, hay que hacerlos públicos tras la primera publicación (apuntado en `docs/tareas.md`).
- Nada de esto ha corrido todavía: se comprobará la primera vez que la CI se ejecute en el pull request de la tarea 06 y, la publicación, con el primer push a `main`.
