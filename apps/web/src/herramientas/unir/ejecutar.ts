import { type Contexto, ErrorHerramienta, type Resultado } from "../contrato";
import { ficha } from "./ficha";
import type { PeticionUnion, RespuestaUnion } from "./protocolo";

export type Opciones = Record<string, never>;

/** Nombre fijo: el resultado no es de ninguno de los originales en concreto. */
const NOMBRE_RESULTADO = "unido.pdf";

/**
 * Une los archivos en el orden recibido. En el navegador lo hace un Web Worker
 * y la interfaz sigue respondiendo; donde no hay `Worker` (las pruebas en
 * Node) se hace en el mismo hilo, con el mismo protocolo.
 */
export async function ejecutar(
  archivos: readonly File[],
  _opciones: Opciones,
  contexto: Contexto,
): Promise<Resultado> {
  const entradas = await Promise.all(
    archivos.map((archivo) => archivo.arrayBuffer()),
  );
  contexto.senal?.throwIfAborted();
  const peticion: PeticionUnion = {
    entradas,
    paginasMaximas: ficha.limites.paginasMaximas,
  };
  const datos =
    typeof Worker === "function"
      ? await unirEnWorker(peticion, contexto)
      : await unirAqui(peticion, contexto);
  return {
    nombre: NOMBRE_RESULTADO,
    datos: new Blob([datos as Uint8Array<ArrayBuffer>], {
      type: "application/pdf",
    }),
  };
}

/** Atiende las respuestas del motor; devuelve `true` cuando ya no habrá más. */
function recibir(
  respuesta: RespuestaUnion,
  { avisarProgreso }: Contexto,
  resolver: (datos: Uint8Array) => void,
  rechazar: (motivo: unknown) => void,
): boolean {
  if (respuesta.tipo === "progreso") {
    avisarProgreso?.(respuesta.fraccion);
    return false;
  }
  if (respuesta.tipo === "resultado") {
    resolver(respuesta.datos);
  } else {
    rechazar(new ErrorHerramienta(respuesta.codigo));
  }
  return true;
}

function unirEnWorker(
  peticion: PeticionUnion,
  contexto: Contexto,
): Promise<Uint8Array> {
  const { senal } = contexto;
  return new Promise((resolver, rechazar) => {
    const worker = new Worker(new URL("./worker.ts", import.meta.url), {
      type: "module",
    });
    const terminar = () => {
      worker.terminate();
      senal?.removeEventListener("abort", alCancelar);
    };
    function alCancelar() {
      // Terminar el worker corta la unión en seco y libera su memoria.
      terminar();
      rechazar(senal?.reason);
    }
    // Un worker que no carga o se queda sin memoria no responde: se falla.
    const alFallar = (evento: Event) => {
      evento.preventDefault();
      terminar();
      rechazar(new ErrorHerramienta("desconocido"));
    };
    senal?.addEventListener("abort", alCancelar, { once: true });
    worker.addEventListener("error", alFallar);
    worker.addEventListener("messageerror", alFallar);
    worker.addEventListener(
      "message",
      (evento: MessageEvent<RespuestaUnion>) => {
        if (recibir(evento.data, contexto, resolver, rechazar)) {
          terminar();
        }
      },
    );
    try {
      worker.postMessage(peticion, peticion.entradas);
    } catch {
      // Por ejemplo, un `ArrayBuffer` que ya no se puede transferir.
      terminar();
      rechazar(new ErrorHerramienta("desconocido"));
    }
  });
}

async function unirAqui(
  peticion: PeticionUnion,
  contexto: Contexto,
): Promise<Uint8Array> {
  const { atenderPeticion } = await import("./protocolo");
  return new Promise((resolver, rechazar) => {
    atenderPeticion(
      peticion,
      (respuesta) => recibir(respuesta, contexto, resolver, rechazar),
      contexto.senal,
    ).catch(rechazar);
  });
}
