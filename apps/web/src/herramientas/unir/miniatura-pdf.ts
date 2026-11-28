/** Tamaño de la miniatura en píxeles CSS; el componente reserva el mismo hueco. */
export const ANCHO_MINIATURA = 48;
export const ALTO_MINIATURA = 64;
/** Una miniatura que tarda más que esto se da por fallida: la cola no se atasca. */
export const TIEMPO_MAXIMO_MS = 15_000;
/** Lo que se espera a que pdf.js suelte un documento antes de seguir con el siguiente. */
const TIEMPO_PARA_SOLTAR_MS = 1_000;

type Pdfjs = typeof import("pdfjs-dist");
type ParametrosDocumento = Parameters<Pdfjs["getDocument"]>[0];

interface PdfjsCargado {
  readonly modulo: Pdfjs;
  /** Se rechaza si el worker de pdf.js deja de funcionar (no carga, se queda sin memoria). */
  readonly caida: Promise<never>;
  /**
   * Termina el worker y olvida esta carga: la siguiente miniatura empieza con
   * uno nuevo. Para cuando se ha caído o se ha quedado ocupado sin contestar.
   */
  descartar(): void;
}

let pdfjs: Promise<PdfjsCargado> | null = null;
/** Las miniaturas se pintan de una en una: veinte PDF a la vez agotarían un móvil. */
let cola: Promise<unknown> = Promise.resolve();

/**
 * Opciones de pdf.js. Solo hace falta una imagen pequeña de la primera página:
 * - Sin `cMapUrl`, `standardFontDataUrl`, `wasmUrl` ni `iccUrl`, y con
 *   `useWorkerFetch: false`: pdf.js no pide nada por la red, ni a este sitio
 *   ni a otro. A cambio, algún texto puede salir con otra fuente y las
 *   imágenes JPX o JBIG2 (PDF escaneados) pueden quedar en blanco.
 * - `maxImageSize` y `canvasMaxAreaInBytes`: una imagen enorme dentro del PDF
 *   no se descodifica entera y no agota la memoria del móvil.
 * - Sin formularios XFA.
 */
export function parametrosDocumento(datos: Uint8Array): ParametrosDocumento {
  return {
    data: datos,
    useWorkerFetch: false,
    maxImageSize: 4096 * 4096,
    canvasMaxAreaInBytes: 32 * 1024 * 1024,
    enableXfa: false,
  };
}

/** pdf.js se descarga la primera vez que hace falta, con su worker servido desde el sitio. */
function cargarPdfjs(): Promise<PdfjsCargado> {
  if (pdfjs !== null) {
    return pdfjs;
  }
  const carga: Promise<PdfjsCargado> = import("pdfjs-dist").then(
    (modulo) => {
      const worker = new Worker(new URL("./pdf-worker.ts", import.meta.url), {
        type: "module",
      });
      const descartar = () => {
        worker.terminate();
        if (modulo.GlobalWorkerOptions.workerPort === worker) {
          modulo.GlobalWorkerOptions.workerPort = null;
        }
        // La siguiente miniatura vuelve a intentarlo con un worker nuevo.
        if (pdfjs === carga) {
          pdfjs = null;
        }
      };
      const caida = new Promise<never>((_, rechazar) => {
        worker.addEventListener(
          "error",
          (evento) => {
            evento.preventDefault();
            descartar();
            rechazar(new Error("El worker de pdf.js ha fallado."));
          },
          { once: true },
        );
      });
      // Si nadie está esperando cuando falla, que no quede un rechazo sin atender.
      caida.catch(() => undefined);
      modulo.GlobalWorkerOptions.workerPort = worker;
      return { modulo, caida, descartar };
    },
    (error: unknown) => {
      // Si falla la descarga, se puede volver a intentar con el siguiente archivo.
      if (pdfjs === carga) {
        pdfjs = null;
      }
      throw error;
    },
  );
  pdfjs = carga;
  return carga;
}

/**
 * Pinta la primera página en PNG. Falla si el PDF no se puede leer, si el
 * worker de pdf.js cae o si tarda demasiado: quien la pide muestra entonces
 * un hueco neutro, y el archivo se puede unir igual.
 */
export function generarMiniatura(
  archivo: Blob,
  senal: AbortSignal,
): Promise<Blob> {
  const turno = cola.then(() => pintar(archivo, senal));
  cola = turno.catch(() => undefined);
  return turno;
}

async function pintar(archivo: Blob, senal: AbortSignal): Promise<Blob> {
  senal.throwIfAborted();
  const { modulo, caida, descartar } = await cargarPdfjs();
  const datos = new Uint8Array(await archivo.arrayBuffer());
  senal.throwIfAborted();
  const tarea = modulo.getDocument(parametrosDocumento(datos));
  const plazo = temporizador(TIEMPO_MAXIMO_MS);
  const cancelacion = alAbortar(senal);
  let agotado = false;
  try {
    return await Promise.race([
      dibujar(tarea),
      caida,
      plazo.promesa.catch((error: unknown) => {
        agotado = true;
        throw error;
      }),
      cancelacion.promesa,
    ]);
  } finally {
    plazo.parar();
    cancelacion.quitar();
    if (agotado) {
      // El worker sigue ocupado con este PDF y las siguientes miniaturas
      // esperarían detrás hasta caer también por tiempo: se termina.
      descartar();
      tarea.destroy().catch(() => undefined);
    } else {
      // Si el worker no contesta, `destroy` tampoco: no se espera para siempre.
      const espera = temporizador(TIEMPO_PARA_SOLTAR_MS);
      await Promise.race([
        tarea.destroy().catch(() => undefined),
        espera.promesa.catch(() => undefined),
      ]);
      espera.parar();
    }
  }
}

type TareaDocumento = ReturnType<Pdfjs["getDocument"]>;

async function dibujar(tarea: TareaDocumento): Promise<Blob> {
  const documento = await tarea.promise;
  const pagina = await documento.getPage(1);
  const original = pagina.getViewport({ scale: 1 });
  const densidad = Math.min(globalThis.devicePixelRatio || 1, 3);
  // Cabe entera en el hueco, también una página muy alargada.
  const escala =
    densidad *
    Math.min(
      ANCHO_MINIATURA / original.width,
      ALTO_MINIATURA / original.height,
    );
  const vista = pagina.getViewport({ scale: escala });
  const lienzo = document.createElement("canvas");
  lienzo.width = Math.max(1, Math.floor(vista.width));
  lienzo.height = Math.max(1, Math.floor(vista.height));
  await pagina.render({ canvas: lienzo, viewport: vista }).promise;
  return new Promise<Blob>((resolver, rechazar) => {
    lienzo.toBlob((imagen) => {
      if (imagen === null) {
        rechazar(new Error("No se ha podido crear la miniatura."));
      } else {
        resolver(imagen);
      }
    }, "image/png");
  });
}

/** Una promesa que se rechaza pasado un tiempo, salvo que se pare antes. */
function temporizador(milisegundos: number) {
  let id: ReturnType<typeof setTimeout> | undefined;
  const promesa = new Promise<never>((_, rechazar) => {
    id = setTimeout(
      () => rechazar(new Error("La miniatura ha tardado demasiado.")),
      milisegundos,
    );
  });
  promesa.catch(() => undefined);
  return { promesa, parar: () => clearTimeout(id) };
}

/** Una promesa que se rechaza al abortar la señal, con su escuchador quitable. */
function alAbortar(senal: AbortSignal) {
  let quitar = (): void => undefined;
  const promesa = new Promise<never>((_, rechazar) => {
    const escuchador = () => rechazar(senal.reason);
    senal.addEventListener("abort", escuchador, { once: true });
    quitar = () => senal.removeEventListener("abort", escuchador);
  });
  promesa.catch(() => undefined);
  return { promesa, quitar: () => quitar() };
}
