import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * pdf.js necesita un lienzo y un worker de verdad: aquí se simulan los dos
 * para probar lo que hace este módulo alrededor (opciones, cola, fallos).
 */
const pdfjs = vi.hoisted(() => ({
  getDocument: vi.fn(),
  GlobalWorkerOptions: { workerPort: null as unknown },
}));
vi.mock("pdfjs-dist", () => pdfjs);

class WorkerFalso extends EventTarget {
  static instancias: WorkerFalso[] = [];
  terminado = false;
  readonly opciones: WorkerOptions | undefined;

  constructor(_url: URL | string, opciones?: WorkerOptions) {
    super();
    this.opciones = opciones;
    WorkerFalso.instancias.push(this);
  }

  terminate() {
    this.terminado = true;
  }

  caer() {
    this.dispatchEvent(new Event("error", { cancelable: true }));
  }
}

interface TareaFalsa {
  promise: Promise<unknown>;
  destroy: ReturnType<typeof vi.fn>;
}

function tareaQueResponde(): TareaFalsa {
  const pagina = {
    getViewport: ({ scale }: { scale: number }) => ({
      width: 600 * scale,
      height: 800 * scale,
    }),
    render: () => ({ promise: Promise.resolve() }),
  };
  return {
    promise: Promise.resolve({ getPage: async () => pagina }),
    destroy: vi.fn(async () => undefined),
  };
}

/** Un documento que nunca termina de cargar y que tampoco se deja destruir. */
function tareaColgada(): TareaFalsa {
  return {
    promise: new Promise(() => undefined),
    destroy: vi.fn(() => new Promise(() => undefined)),
  };
}

const pdf = () => new Blob(["%PDF-1.4"], { type: "application/pdf" });

/**
 * Una miniatura normal antes de simular el reloj: cargar módulos usa
 * temporizadores, y con el reloj simulado la carga no acabaría.
 */
async function precargar(
  generar: (archivo: Blob, senal: AbortSignal) => Promise<Blob>,
) {
  await generar(pdf(), new AbortController().signal);
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
}

/** Módulo nuevo en cada prueba: guarda pdf.js, su worker y la cola. */
async function cargar() {
  vi.resetModules();
  return import("./miniatura-pdf");
}

beforeEach(() => {
  WorkerFalso.instancias = [];
  pdfjs.GlobalWorkerOptions.workerPort = null;
  pdfjs.getDocument.mockReset();
  pdfjs.getDocument.mockImplementation(tareaQueResponde);
  vi.stubGlobal("Worker", WorkerFalso);
  // En Node no hay DOM: basta un lienzo que devuelva un PNG.
  vi.stubGlobal("document", {
    createElement: () => ({
      width: 0,
      height: 0,
      toBlob(llamar: (imagen: Blob | null) => void) {
        llamar(new Blob(["png"], { type: "image/png" }));
      },
    }),
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("miniaturas con pdf.js", () => {
  it("devuelve un PNG de la primera página", async () => {
    const { generarMiniatura } = await cargar();
    const imagen = await generarMiniatura(pdf(), new AbortController().signal);
    expect(imagen.type).toBe("image/png");
  });

  it("pdf.js no recibe ninguna URL ni puede pedir nada por la red", async () => {
    const { generarMiniatura } = await cargar();
    await generarMiniatura(pdf(), new AbortController().signal);
    const [parametros] = pdfjs.getDocument.mock.calls[0] as [
      Record<string, unknown>,
    ];
    for (const clave of [
      "url",
      "cMapUrl",
      "standardFontDataUrl",
      "wasmUrl",
      "iccUrl",
      "docBaseUrl",
    ]) {
      expect(parametros, clave).not.toHaveProperty(clave);
    }
    expect(
      Object.values(parametros).filter((valor) => typeof valor === "string"),
    ).toEqual([]);
    expect(parametros.useWorkerFetch).toBe(false);
    expect(parametros.enableXfa).toBe(false);
    expect(parametros.maxImageSize).toBe(4096 * 4096);
    expect(parametros.canvasMaxAreaInBytes).toBeGreaterThan(0);
    expect(parametros.data).toBeInstanceOf(Uint8Array);
  });

  it("usa un solo worker de pdf.js, de módulo, para todas las miniaturas", async () => {
    const { generarMiniatura } = await cargar();
    const senal = new AbortController().signal;
    await generarMiniatura(pdf(), senal);
    await generarMiniatura(pdf(), senal);
    expect(WorkerFalso.instancias).toHaveLength(1);
    expect(WorkerFalso.instancias[0].opciones?.type).toBe("module");
    expect(pdfjs.GlobalWorkerOptions.workerPort).toBe(
      WorkerFalso.instancias[0],
    );
  });

  it("si el worker de pdf.js cae, falla esa miniatura y la siguiente usa uno nuevo", async () => {
    const { generarMiniatura } = await cargar();
    const senal = new AbortController().signal;
    const colgada = tareaColgada();
    pdfjs.getDocument.mockImplementationOnce(() => colgada);

    const primera = generarMiniatura(pdf(), senal);
    const segunda = generarMiniatura(pdf(), senal);
    await vi.waitFor(() => expect(pdfjs.getDocument).toHaveBeenCalledTimes(1));
    WorkerFalso.instancias[0].caer();

    await expect(primera).rejects.toThrow();
    expect(WorkerFalso.instancias[0].terminado).toBe(true);
    expect(colgada.destroy).toHaveBeenCalled();
    await expect(segunda).resolves.toBeInstanceOf(Blob);
    expect(WorkerFalso.instancias).toHaveLength(2);
  });

  it("una miniatura que no termina se da por fallida y no atasca la cola", async () => {
    const { generarMiniatura, TIEMPO_MAXIMO_MS } = await cargar();
    const senal = new AbortController().signal;
    await precargar(generarMiniatura);
    pdfjs.getDocument.mockImplementationOnce(tareaColgada);

    const primera = generarMiniatura(pdf(), senal);
    primera.catch(() => undefined);
    const segunda = generarMiniatura(pdf(), senal);
    await vi.advanceTimersByTimeAsync(0);
    expect(pdfjs.getDocument).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(TIEMPO_MAXIMO_MS);
    // `destroy` tampoco contesta: se deja de esperar al cabo de un momento.
    await vi.advanceTimersByTimeAsync(1_000);
    await expect(primera).rejects.toThrow();
    await expect(segunda).resolves.toBeInstanceOf(Blob);
  });

  it("al pasar el plazo termina el worker ocupado y la siguiente usa uno nuevo", async () => {
    const { generarMiniatura, TIEMPO_MAXIMO_MS } = await cargar();
    const senal = new AbortController().signal;
    await precargar(generarMiniatura);
    const colgada = tareaColgada();
    pdfjs.getDocument.mockImplementationOnce(() => colgada);

    const primera = generarMiniatura(pdf(), senal);
    primera.catch(() => undefined);
    const segunda = generarMiniatura(pdf(), senal);
    await vi.advanceTimersByTimeAsync(0);
    // La precarga y la colgada; la segunda espera su turno.
    expect(pdfjs.getDocument).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(TIEMPO_MAXIMO_MS);
    await expect(primera).rejects.toThrow();
    expect(WorkerFalso.instancias[0].terminado).toBe(true);
    expect(colgada.destroy).toHaveBeenCalled();
    // Sin esperar a que `destroy` conteste: la siguiente va enseguida a otro worker.
    await expect(segunda).resolves.toBeInstanceOf(Blob);
    expect(WorkerFalso.instancias).toHaveLength(2);
    expect(WorkerFalso.instancias[1].terminado).toBe(false);
    expect(pdfjs.GlobalWorkerOptions.workerPort).toBe(
      WorkerFalso.instancias[1],
    );
  });

  it("abortar corta la miniatura en curso y la cola sigue", async () => {
    const { generarMiniatura } = await cargar();
    await precargar(generarMiniatura);
    pdfjs.getDocument.mockImplementationOnce(tareaColgada);
    const controlador = new AbortController();

    const primera = generarMiniatura(pdf(), controlador.signal);
    primera.catch(() => undefined);
    const segunda = generarMiniatura(pdf(), new AbortController().signal);
    await vi.advanceTimersByTimeAsync(0);
    expect(pdfjs.getDocument).toHaveBeenCalledTimes(2);
    controlador.abort();
    await vi.advanceTimersByTimeAsync(1_000);

    await expect(primera).rejects.toMatchObject({ name: "AbortError" });
    await expect(segunda).resolves.toBeInstanceOf(Blob);
  });

  it("con la señal ya abortada no carga nada", async () => {
    const { generarMiniatura } = await cargar();
    const controlador = new AbortController();
    controlador.abort();
    await expect(generarMiniatura(pdf(), controlador.signal)).rejects.toThrow();
    expect(pdfjs.getDocument).not.toHaveBeenCalled();
  });
});
