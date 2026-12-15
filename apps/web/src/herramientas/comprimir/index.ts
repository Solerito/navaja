import type { HerramientaServidor } from "../contrato";
import { ficha } from "./ficha";
import { type Opciones, opcionesPorDefecto } from "./opciones";
import { SelectorNivel } from "./selector-nivel";

/**
 * Comprimir en el servidor con Ghostscript, en tres niveles. Si el resultado
 * no pesa menos, el servidor devuelve el original con el aviso
 * «original-devuelto».
 */
export const comprimir: HerramientaServidor<Opciones> = {
  ficha,
  opcionesPorDefecto,
  Opciones: SelectorNivel,
};
