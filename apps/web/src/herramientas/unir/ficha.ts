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
} as const satisfies Ficha<"navegador">;
