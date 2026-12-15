import { esFaltaDeMemoria } from "../memoria";
import type { Aviso, CodigoError } from "../tipos";
import { FalloUnion, unirPdf } from "./motor";

/** Lo que el hilo principal manda al worker. Los `ArrayBuffer` se transfieren. */
export interface PeticionUnion {
  readonly entradas: ArrayBuffer[];
  readonly paginasMaximas: number;
}

/**
 * Lo que el worker devuelve: que ha recibido el trabajo, avisos de progreso
 * y, al final, el PDF o un código de error (con la posición del archivo que
 * lo causa, si es de uno en concreto).
 */
export type RespuestaUnion =
  /**
   * Lo primero, antes de leer nada: si después el worker muere sin responder,
   * no es que no haya cargado, sino que se ha quedado sin memoria.
   */
  | { readonly tipo: "en-marcha" }
  | { readonly tipo: "progreso"; readonly fraccion: number }
  | {
      readonly tipo: "resultado";
      readonly datos: Uint8Array;
      readonly aviso?: Aviso;
    }
  | {
      readonly tipo: "error";
      readonly codigo: CodigoError;
      readonly archivo?: number;
    };

export type Responder = (
  respuesta: RespuestaUnion,
  transferir?: Transferable[],
) => void;

/**
 * Atiende una petición y responde siempre, también si falla: así la interfaz
 * nunca se queda esperando. Solo viajan el código del error y la posición del
 * archivo, nunca el mensaje ni el contenido del archivo.
 */
export async function atenderPeticion(
  { entradas, paginasMaximas }: PeticionUnion,
  responder: Responder,
  senal?: AbortSignal,
): Promise<void> {
  responder({ tipo: "en-marcha" });
  try {
    const { datos, firmada } = await unirPdf(entradas, {
      paginasMaximas,
      senal,
      avisarProgreso: (fraccion) => responder({ tipo: "progreso", fraccion }),
    });
    responder(
      firmada
        ? { tipo: "resultado", datos, aviso: "firma-invalidada" }
        : { tipo: "resultado", datos },
      [datos.buffer],
    );
  } catch (error) {
    if (senal?.aborted) {
      throw error;
    }
    responder(respuestaDeError(error));
  }
}

function respuestaDeError(error: unknown): RespuestaUnion {
  if (error instanceof FalloUnion) {
    return error.archivo === undefined
      ? { tipo: "error", codigo: error.codigo }
      : { tipo: "error", codigo: error.codigo, archivo: error.archivo };
  }
  // Por ejemplo, al guardar el resultado.
  return {
    tipo: "error",
    codigo: esFaltaDeMemoria(error) ? "sin-memoria" : "desconocido",
  };
}
