import type { CodigoError } from "../tipos";

export interface OpcionesFallo extends ErrorOptions {
  /** Posición (desde 0) del archivo que lo causa, si es de uno en concreto. */
  readonly archivo?: number;
}

/**
 * Fallo esperado de la unión, con un código del contrato. No lleva textos: el
 * motor corre dentro de un worker y el mensaje lo pone la interfaz. Tampoco
 * nombres de archivo: solo la posición, y la interfaz pone el nombre.
 */
export class FalloUnion extends Error {
  readonly codigo: CodigoError;
  readonly archivo?: number;

  constructor(codigo: CodigoError, opciones?: OpcionesFallo) {
    super(codigo, opciones);
    this.name = "FalloUnion";
    this.codigo = codigo;
    if (opciones?.archivo !== undefined) {
      this.archivo = opciones.archivo;
    }
  }
}
