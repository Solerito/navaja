# 0001. Caché de respuestas de Next solo en memoria

Estado: propuesta en la tarea 05 (pull request en revisión).

## Contexto

Las páginas de herramienta salen de una ruta dinámica, `/herramientas/[id]`. Por cada URL pedida bajo esa ruta, también las inventadas, Next 16 guarda la respuesta en su caché y por defecto escribe unos 5 archivos en `.next/server/route-cache`, sin límite. Cualquiera podía llenar el disco del servidor pidiendo URL al azar.

Además, en la imagen el disco del contenedor es de solo lectura ([decisión 0002](0002-contenedores-endurecidos-sin-salida-a-internet.md)), así que Next no debería necesitar escribir en él.

## Decisión

En `apps/web/next.config.ts`:
- `experimental.isrFlushToDisk: false`: la caché de respuestas no se escribe en disco.
- `cacheMaxMemorySize: 32 MB`: la caché en memoria es una LRU con ese tope.

La opción es experimental y no está documentada. Se eligió tras leer el código de Next 16.4 y medirlo con el build `standalone`: después de 20.000 URL inventadas no se había escrito ningún archivo.

## Alternativas descartadas

- **Dejar el comportamiento por defecto con un disco escribible**: el disco se llena sin límite.
- **Un tmpfs para `.next/server/route-cache`**: acota el tamaño, pero resta memoria al contenedor igual que la caché en memoria y no expulsa nada: cuando se llena, las escrituras fallan como en un disco de solo lectura.
- **Solo el disco de solo lectura, sin cambiar la configuración**: Next registra el fallo de escritura y sigue respondiendo, pero el registro se llena de fallos cada vez que intenta escribir.
- **Rechazar antes de Next los ids que no están en el registro**: reduce el problema, pero no cubre las URL válidas y no sustituye a lo anterior. Queda como mejora para la tarea 18.

## Consecuencias

- Next no escribe en disco y su caché ocupa como mucho 32 MB de los 512 MB de la web. Se pierde al reiniciar el contenedor.
- Al ser una opción sin documentar, puede cambiar o desaparecer al actualizar Next. `src/configuracion-next.test.ts` comprueba que sigue en la configuración, pero no lo que hace Next con ella: tras cada actualización de Next hay que repetir la medida.
- No cubre otra estructura de Next que crece con cada ruta distinta (un `Map` sin límite en memoria); está apuntada en `docs/tareas.md` para la tarea 18.
- Aún no se ha comprobado dentro del contenedor con el disco de solo lectura: en el equipo de desarrollo no hay Docker.
