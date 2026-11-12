import type { HerramientaNavegador } from "../contrato";
import { ejecutar, type Opciones } from "./ejecutar";
import { ficha } from "./ficha";

/** Herramienta de prueba del flujo; se retira cuando llegue «unir» (tarea 07). */
export const ejemploNavegador: HerramientaNavegador<Opciones> = {
  ficha,
  opcionesPorDefecto: {},
  ejecutar,
};
