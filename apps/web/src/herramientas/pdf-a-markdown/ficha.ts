import type { Ficha } from "../contrato";

/** Los mismos límites que la ficha del servidor (`apps/api/.../pdf_a_markdown`). */
export const ficha = {
  id: "pdf-a-markdown",
  donde: "servidor",
  entrada: { minimoArchivos: 1, maximoArchivos: 1 },
  limites: { tamanoMaximoBytes: 50 * 1024 * 1024, paginasMaximas: 150 },
} as const satisfies Ficha<"servidor">;
