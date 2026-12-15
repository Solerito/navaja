import {
  type Aviso,
  type CodigoError,
  type Contexto,
  ErrorHerramienta,
  type Resultado,
} from "../contrato";
import { hablaDeMemoria } from "../memoria";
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
  const { datos, aviso } =
    typeof Worker === "function"
      ? await unirEnWorker(peticion, contexto)
      : await unirAqui(peticion, contexto);
  const blob = new Blob([datos as Uint8Array<ArrayBuffer>], {
    type: "application/pdf",
  });
  // Solo el aviso que puede dar unir: lo que llegue del worker no se acepta a ciegas.
  return aviso === "firma-invalidada"
    ? { nombre: NOMBRE_RESULTADO, datos: blob, aviso }
    : { nombre: NOMBRE_RESULTADO, datos: blob };
}

interface Unido {
  readonly datos: Uint8Array;
  readonly aviso?: Aviso;
}

/** Atiende las respuestas del motor; devuelve `true` cuando ya no habrá más. */
function recibir(
  respuesta: RespuestaUnion,
  { avisarProgreso }: Contexto,
  resolver: (unido: Unido) => void,
  rechazar: (motivo: unknown) => void,
): boolean {
  if (respuesta.tipo === "en-marcha") {
    return false;
  }
  if (respuesta.tipo === "progreso") {
    avisarProgreso?.(respuesta.fraccion);
    return false;
  }
  if (respuesta.tipo === "resultado") {
    resolver({ datos: respuesta.datos, aviso: respuesta.aviso });
  } else {
    const { codigo, archivo } = respuesta;
    rechazar(
      new ErrorHerramienta(
        codigo,
        // La posición la pone el motor; aun así, solo se acepta si es de un archivo.
        Number.isInteger(archivo) ? { archivo } : undefined,
      ),
    );
  }
  return true;
}

function unirEnWorker(
  peticion: PeticionUnion,
  contexto: Contexto,
): Promise<Unido> {
  const { senal } = contexto;
  return new Promise((resolver, rechazar) => {
    const worker = new Worker(new URL("./worker.ts", import.meta.url), {
      type: "module",
    });
    /** Si el motor ya ha dicho que ha recibido el trabajo. */
    let enMarcha = false;
    /**
     * Corta el worker y deja de escucharlo: un mensaje que ya estuviera en
     * camino (un progreso tardío) no llega a la interfaz.
     */
    const terminar = () => {
      worker.removeEventListener("message", alRecibir);
      worker.removeEventListener("error", alMorir);
      worker.removeEventListener("messageerror", alNoPoderLeer);
      worker.terminate();
      senal?.removeEventListener("abort", alCancelar);
    };
    function alCancelar() {
      // Terminar el worker corta la unión en seco y libera su memoria.
      terminar();
      rechazar(senal?.reason);
    }
    function fallar(evento: Event, codigo: CodigoError) {
      evento.preventDefault();
      terminar();
      rechazar(new ErrorHerramienta(codigo));
    }
    function alMorir(evento: Event) {
      fallar(evento, codigoAlMorir(evento, enMarcha));
    }
    // Una respuesta que no se puede leer.
    function alNoPoderLeer(evento: Event) {
      fallar(evento, "desconocido");
    }
    function alRecibir(evento: MessageEvent<RespuestaUnion>) {
      enMarcha = true;
      if (recibir(evento.data, contexto, resolver, rechazar)) {
        terminar();
      }
    }
    senal?.addEventListener("abort", alCancelar, { once: true });
    worker.addEventListener("error", alMorir);
    worker.addEventListener("messageerror", alNoPoderLeer);
    worker.addEventListener("message", alRecibir);
    try {
      worker.postMessage(peticion, peticion.entradas);
    } catch {
      // Por ejemplo, un `ArrayBuffer` que ya no se puede transferir.
      terminar();
      rechazar(new ErrorHerramienta("desconocido"));
    }
  });
}

/**
 * Por qué ha muerto el worker sin responder. Antes de «en marcha», no ha
 * llegado a cargar: `desconocido`. Después, el motor captura todos sus errores
 * y siempre responde, así que lo normal es que se haya quedado sin memoria;
 * pero solo se dice si el mensaje del error habla de memoria o no hay mensaje
 * (algunos navegadores no lo dan). Con otro mensaje, `desconocido`.
 */
function codigoAlMorir(evento: Event, enMarcha: boolean): CodigoError {
  if (!enMarcha) {
    return "desconocido";
  }
  const { message } = evento as { message?: unknown };
  const mensaje = typeof message === "string" ? message : "";
  return mensaje === "" || hablaDeMemoria(mensaje)
    ? "sin-memoria"
    : "desconocido";
}

async function unirAqui(
  peticion: PeticionUnion,
  contexto: Contexto,
): Promise<Unido> {
  const { atenderPeticion } = await import("./protocolo");
  return new Promise((resolver, rechazar) => {
    atenderPeticion(
      peticion,
      (respuesta) => recibir(respuesta, contexto, resolver, rechazar),
      contexto.senal,
    ).catch(rechazar);
  });
}
