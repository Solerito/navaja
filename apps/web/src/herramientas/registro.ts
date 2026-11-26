import type { Herramienta } from "./contrato";
import { unir } from "./unir";

/** Herramientas activas. Añadir una es crear su carpeta y apuntarla aquí. */
export const herramientas: readonly Herramienta[] = [unir];

export function obtenerHerramienta(id: string): Herramienta | undefined {
  return herramientas.find((herramienta) => herramienta.ficha.id === id);
}
