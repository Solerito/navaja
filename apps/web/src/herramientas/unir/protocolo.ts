import type { Aviso, CodigoError } from "../tipos";
import { FalloUnion, unirPdf } from "./motor";

/** Lo que el hilo principal manda al worker. Los `ArrayBuffer` se transfieren. */
export interface PeticionUnion {
  readonly entradas: ArrayBuffer[];
  readonly paginasMaximas: number;
}

/** Lo que el worker devuelve: avisos de progreso y, al final, el PDF o un código de error. */
export type RespuestaUnion =
  | { readonly tipo: "progreso"; readonly fraccion: number }
  | {
      readonly tipo: "resultado";
      readonly datos: Uint8Array;
      readonly aviso?: Aviso;
    }
  | { readonly tipo: "error"; readonly codigo: CodigoError };

export type Responder = (
  respuesta: RespuestaUnion,
  transferir?: Transferable[],
) => void;

/**
 * Atiende una petición y responde siempre, también si falla: así la interfaz
 * nunca se queda esperando. Solo viaja el código del error, nunca el mensaje
 * ni el contenido del archivo.
 */
export async function atenderPeticion(
  { entradas, paginasMaximas }: PeticionUnion,
  responder: Responder,
  senal?: AbortSignal,
): Promise<void> {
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
    responder({
      tipo: "error",
      codigo: error instanceof FalloUnion ? error.codigo : "desconocido",
    });
  }
}
