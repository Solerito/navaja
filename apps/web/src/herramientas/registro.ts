import type { Herramienta } from "./contrato";
import { ejemploNavegador } from "./ejemplo-navegador";

/** Herramientas activas. Añadir una es crear su carpeta y apuntarla aquí. */
export const herramientas: readonly Herramienta[] = [ejemploNavegador];

export function obtenerHerramienta(id: string): Herramienta | undefined {
  return herramientas.find((herramienta) => herramienta.ficha.id === id);
}
