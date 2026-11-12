import type { Ficha } from "../contrato";

export const ficha = {
  id: "ejemplo-navegador",
  donde: "navegador",
  entrada: { minimoArchivos: 1, maximoArchivos: 1 },
  limites: { tamanoMaximoBytes: 50 * 1024 * 1024, paginasMaximas: 300 },
} as const satisfies Ficha<"navegador">;
