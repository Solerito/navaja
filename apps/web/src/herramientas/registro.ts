import { comprimir } from "./comprimir";
import type { Herramienta } from "./contrato";
import { pdfAMarkdown } from "./pdf-a-markdown";
import { unir } from "./unir";

/** Herramientas activas. Añadir una es crear su carpeta y apuntarla aquí. */
export const herramientas: readonly Herramienta[] = [
  unir,
  comprimir,
  pdfAMarkdown,
];

export function obtenerHerramienta(id: string): Herramienta | undefined {
  return herramientas.find((herramienta) => herramienta.ficha.id === id);
}
