import type { Ficha } from "../contrato";

/**
 * Límites pensados para que la unión quepa en la memoria de un móvil: todo se
 * hace en el navegador y los archivos, lo que lee pdf-lib y el resultado están
 * a la vez en memoria.
 * - De 2 a 20 archivos: con uno no hay nada que unir; 20 cubre casi cualquier
 *   expediente sin que la lista se vuelva inmanejable en una pantalla pequeña.
 * - 50 MB por archivo, como en el servidor, y 200 MB entre todos: con 20
 *   archivos de 50 MB, el navegador de un móvil se quedaría sin memoria.
 * - 500 páginas en total (aquí cuenta el resultado, no cada archivo): pdf-lib
 *   guarda cada objeto del PDF como un objeto de JavaScript y el coste crece
 *   con las páginas más que con los bytes.
 *
 * Aviso de memoria (no bloquea; ver `avisarPorMemoria` en `memoria.ts`): al
 * unir, los archivos están en memoria unas cuatro veces a la vez (los bytes,
 * lo que lee pdf-lib, el resultado y su copia para descargarlo), y un móvil
 * deja a una pestaña, con suerte, en torno a 1/8 de su memoria antes de
 * cerrarla. Así que se avisa cuando el total pasa de 1/32 de la memoria:
 * - Con `navigator.deviceMemory` (Chrome y derivados), 32 MB por GB: 64 MB
 *   con 2 GB, 128 MB con 4 GB; con 8 GB (el tope que da Chrome), nunca,
 *   porque pasa de los 200 MB permitidos.
 * - Sin ese dato (Safari y Firefox) solo en pantallas táctiles, a partir de
 *   96 MB: lo que tocaría a un móvil de 3 GB, uno modesto de hoy.
 */
export const ficha = {
  id: "unir",
  donde: "navegador",
  entrada: { minimoArchivos: 2, maximoArchivos: 20 },
  limites: {
    tamanoMaximoBytes: 50 * 1024 * 1024,
    tamanoTotalMaximoBytes: 200 * 1024 * 1024,
    paginasMaximas: 500,
  },
  avisoMemoria: {
    bytesPorGb: 32 * 1024 * 1024,
    bytesSinDato: 96 * 1024 * 1024,
  },
} as const satisfies Ficha<"navegador">;
