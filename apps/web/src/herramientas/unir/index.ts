import type { HerramientaNavegador } from "../contrato";
import { AntesDeUnir } from "./antes-de-unir";
import { ejecutar, type Opciones } from "./ejecutar";
import { ficha } from "./ficha";
import { ListaUnir } from "./lista";

/** Une varios PDF en uno, en el navegador, en el orden que elija quien la usa. */
export const unir: HerramientaNavegador<Opciones> = {
  ficha,
  opcionesPorDefecto: {},
  ejecutar,
  listaArchivos: ListaUnir,
  Opciones: AntesDeUnir,
};
