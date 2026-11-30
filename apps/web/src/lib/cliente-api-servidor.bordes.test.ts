import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { comprimir } from "@/herramientas/comprimir";
import { type CodigoError, ErrorHerramienta } from "@/herramientas/contrato";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { type EtapaServidor, ejecutarEnServidor } from "./cliente-api";

/**
 * `ejecutarEnServidor` cuando el servidor (o la red) se porta mal, con
 * temporizadores falsos: el intervalo entre consultas es el de verdad y se
 * avanza a mano. Lo importante, además del código de error, es que tras un
 * final (bueno o malo) o tras cancelar no salen más peticiones.
 */

const ID = `${"d".repeat(40)}_-3`;
const URL_ESTADO = `/api/trabajos/${ID}`;
const URL_RESULTADO = `${URL_ESTADO}/resultado`;

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

function estado(valor: unknown, extra: Record<string, unknown> = {}) {
  return {
    estado: valor,
    donde: "servidor",
    progreso: null,
    codigo: null,
    aviso: null,
    ...extra,
  };
}

function descarga(nombre = "comprimido.pdf"): Response {
  return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d]), {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="${nombre}"`,
    },
  });
}

type Respuesta = Response | (() => Response | Promise<Response>);

/**
 * Responde a crear y a descargar, y a cada consulta con lo siguiente de la
 * lista (la última se repite). Apunta cada llamada con su señal.
 */
function servidor(consultas: Respuesta[], resultado: Respuesta = descarga) {
  let n = 0;
  const llamadas: { url: string; senal?: AbortSignal | null }[] = [];
  const falso = vi.fn(async (url: string, init?: RequestInit) => {
    llamadas.push({ url, senal: init?.signal });
    if (init?.signal?.aborted) {
      throw new DOMException("Abortado", "AbortError");
    }
    if (init?.method === "POST") {
      return json({ id: ID, estado: "en-cola", donde: "servidor" }, 202);
    }
    const r =
      url === URL_RESULTADO
        ? resultado
        : consultas[Math.min(n++, consultas.length - 1)];
    return typeof r === "function" ? r() : r.clone();
  });
  vi.stubGlobal("fetch", falso);
  return {
    llamadas,
    consultas: () => llamadas.filter(({ url }) => url === URL_ESTADO).length,
    descargas: () => llamadas.filter(({ url }) => url === URL_RESULTADO).length,
  };
}

async function codigoDe(promesa: Promise<unknown>): Promise<CodigoError> {
  try {
    await promesa;
  } catch (error) {
    expect(error).toBeInstanceOf(ErrorHerramienta);
    return (error as ErrorHerramienta).codigo;
  }
  throw new Error("No ha fallado");
}

function ejecutar(contexto: Parameters<typeof ejecutarEnServidor>[3] = {}) {
  return ejecutarEnServidor(
    comprimir,
    [crearPdfDePrueba()],
    comprimir.opcionesPorDefecto,
    contexto,
  );
}

/** Avanza el reloj de sobra para que, si quedara un bucle vivo, preguntara más. */
async function dejarPasarMucho() {
  await vi.advanceTimersByTimeAsync(10_000);
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("ejecutarEnServidor: estados que no se conocen", () => {
  it.each(["pausado", "", null, 7, "TERMINADO"])(
    "un estado desconocido (%o) a mitad es «desconocido» y no se descarga nada",
    async (valor) => {
      const s = servidor([json(estado("en-cola")), json(estado(valor))]);
      const promesa = codigoDe(ejecutar());
      await vi.advanceTimersByTimeAsync(1000);
      expect(await promesa).toBe("desconocido");
      await dejarPasarMucho();
      expect(s.consultas()).toBe(2);
      expect(s.descargas()).toBe(0);
    },
  );

  it("un aviso desconocido al terminar no gasta la descarga única", async () => {
    const s = servidor([
      json(estado("terminado", { aviso: "pagina-perdida" })),
    ]);
    expect(await codigoDe(ejecutar())).toBe("desconocido");
    await dejarPasarMucho();
    expect(s.descargas()).toBe(0);
  });

  it("un aviso mientras sigue en cola o con error se ignora", async () => {
    servidor([
      json(estado("en-cola", { aviso: "original-devuelto" })),
      json(estado("error", { aviso: "otro", codigo: "tiempo-agotado" })),
    ]);
    const promesa = codigoDe(ejecutar());
    await vi.advanceTimersByTimeAsync(1000);
    expect(await promesa).toBe("tiempo-agotado");
  });

  it("el aviso es el del último estado, el de «terminado»", async () => {
    servidor(
      [
        json(estado("procesando", { aviso: "original-devuelto" })),
        json(estado("terminado", { aviso: null })),
      ],
      descarga("comprimido.pdf"),
    );
    const promesa = ejecutar();
    await vi.advanceTimersByTimeAsync(1000);
    const resultado = await promesa;
    expect(resultado.aviso).toBeUndefined();
  });

  it("un `donde` que cambia a uno desconocido a mitad es «desconocido»", async () => {
    servidor([
      json(estado("en-cola")),
      json({ ...estado("procesando"), donde: "navegador" }),
    ]);
    const promesa = codigoDe(ejecutar());
    await vi.advanceTimersByTimeAsync(1000);
    expect(await promesa).toBe("desconocido");
  });
});

describe("ejecutarEnServidor: fallos a mitad", () => {
  it("un 404 a mitad (caducado) es «trabajo-no-encontrado» y deja de preguntar", async () => {
    const s = servidor([
      json(estado("en-cola")),
      json(estado("procesando")),
      json({ codigo: "trabajo-no-encontrado" }, 404),
    ]);
    const promesa = codigoDe(ejecutar());
    await vi.advanceTimersByTimeAsync(2000);
    expect(await promesa).toBe("trabajo-no-encontrado");
    await dejarPasarMucho();
    expect(s.consultas()).toBe(3);
    expect(s.descargas()).toBe(0);
  });

  it("un 503 al subir (cola llena) es «cola-llena» y no pregunta nada", async () => {
    const falso = vi.fn(async () => json({ codigo: "cola-llena" }, 503));
    vi.stubGlobal("fetch", falso);
    expect(await codigoDe(ejecutar())).toBe("cola-llena");
    await dejarPasarMucho();
    expect(falso).toHaveBeenCalledTimes(1);
  });

  it("sin red en una consulta es «desconocido» y no lo vuelve a intentar", async () => {
    const s = servidor([
      json(estado("en-cola")),
      () => {
        throw new TypeError("Failed to fetch");
      },
    ]);
    const promesa = codigoDe(ejecutar());
    await vi.advanceTimersByTimeAsync(1000);
    expect(await promesa).toBe("desconocido");
    await dejarPasarMucho();
    expect(s.consultas()).toBe(2);
  });

  it("si la descarga ya no está (404) es «trabajo-no-encontrado»", async () => {
    servidor(
      [json(estado("terminado"))],
      json({ codigo: "trabajo-no-encontrado" }, 404),
    );
    expect(await codigoDe(ejecutar())).toBe("trabajo-no-encontrado");
  });

  it("la descarga se pide una sola vez aunque falle", async () => {
    const s = servidor(
      [json(estado("terminado"))],
      () => new Response("x", { status: 500 }),
    );
    expect(await codigoDe(ejecutar())).toBe("desconocido");
    await dejarPasarMucho();
    expect(s.descargas()).toBe(1);
  });
});

describe("ejecutarEnServidor: después de terminar o de cancelar", () => {
  it("tras terminar no se hacen más consultas", async () => {
    const s = servidor([json(estado("en-cola")), json(estado("terminado"))]);
    const promesa = ejecutar();
    await vi.advanceTimersByTimeAsync(1000);
    await promesa;
    const antes = s.llamadas.length;
    await dejarPasarMucho();
    expect(s.llamadas.length).toBe(antes);
    expect(s.descargas()).toBe(1);
  });

  it("una respuesta que llega tarde tras cancelar no provoca consultas", async () => {
    // La subida tarda; el `fetch` falso no hace caso de la señal (como una
    // respuesta que ya venía de camino).
    let responder: (r: Response) => void = () => {};
    const llamadas: {
      url: string;
      metodo?: string;
      senal?: AbortSignal | null;
    }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) => {
        llamadas.push({ url, metodo: init?.method, senal: init?.signal });
        if (init?.method === "POST") {
          return new Promise<Response>((resolver) => {
            responder = resolver;
          });
        }
        return Promise.resolve(json(estado("en-cola")));
      }),
    );
    const controlador = new AbortController();
    const etapas: EtapaServidor[] = [];
    const promesa = codigoDe(
      ejecutar({
        senal: controlador.signal,
        avisarEtapa: (etapa) => etapas.push(etapa),
      }),
    );
    await vi.advanceTimersByTimeAsync(0);
    controlador.abort();
    responder(json({ id: ID, estado: "en-cola", donde: "servidor" }, 202));
    expect(await promesa).toBe("cancelado");
    await dejarPasarMucho();
    // Ninguna consulta sale con la señal sin cancelar después de la subida (un
    // `fetch` de verdad con la señal cancelada ni llega a la red). Solo sale,
    // una vez, la que pide al servidor borrar el trabajo que sí se creó.
    const despues = llamadas.slice(1);
    const borrados = despues.filter(({ metodo }) => metodo === "DELETE");
    expect(borrados.map(({ url }) => url)).toEqual([`/api/trabajos/${ID}`]);
    expect(
      despues
        .filter(({ metodo }) => metodo !== "DELETE")
        .every(({ senal }) => senal?.aborted === true),
    ).toBe(true);
    expect(etapas[0]).toBe("subiendo");
  });

  it("cancelar durante la descarga es «cancelado»", async () => {
    const controlador = new AbortController();
    servidor([json(estado("terminado"))], () => {
      controlador.abort();
      throw new DOMException("Abortado", "AbortError");
    });
    expect(await codigoDe(ejecutar({ senal: controlador.signal }))).toBe(
      "cancelado",
    );
  });
});
