import type { CodigoError } from "../tipos";

/**
 * Fallo esperado de la unión, con un código del contrato. No lleva textos: el
 * motor corre dentro de un worker y el mensaje lo pone la interfaz.
 */
export class FalloUnion extends Error {
  readonly codigo: CodigoError;

  constructor(codigo: CodigoError, opciones?: ErrorOptions) {
    super(codigo, opciones);
    this.name = "FalloUnion";
    this.codigo = codigo;
  }
}
