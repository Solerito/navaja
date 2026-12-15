import type { Ficha } from "../contrato";

/** Los mismos límites que la ficha del servidor (`apps/api/.../comprimir`). */
export const ficha = {
  id: "comprimir",
  donde: "servidor",
  entrada: { minimoArchivos: 1, maximoArchivos: 1 },
  limites: { tamanoMaximoBytes: 50 * 1024 * 1024, paginasMaximas: 300 },
} as const satisfies Ficha<"servidor">;
