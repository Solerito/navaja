import { afterEach, describe, expect, it, vi } from "vitest";
import { comprimir } from "@/herramientas/comprimir";
import {
  type CodigoError,
  ErrorHerramienta,
  type HerramientaServidor,
} from "@/herramientas/contrato";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import {
  consultarEstado,
  type EtapaServidor,
  ejecutarEnServidor,
  INTERVALO_CONSULTA_MS,
} from "./cliente-api";

const ID = `${"b".repeat(40)}_-1`;
const PDF_RESULTADO = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d, 0x31]);

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

function estado(
  valor: "en-cola" | "procesando" | "terminado" | "error",
  extra: Record<string, unknown> = {},
) {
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
  return new Response(PDF_RESULTADO, {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="${nombre}"`,
    },
  });
}

/** El servidor de mentira: crea el trabajo, da los estados en orden y sirve la descarga. */
function servidorFalso(
  estados: unknown[],
  { resultado = descarga() }: { resultado?: Response } = {},
) {
  let consulta = 0;
  const falso = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.signal?.aborted) {
      throw new DOMException("Abortado", "AbortError");
    }
    if (init?.method === "POST") {
      return json({ id: ID, estado: "en-cola", donde: "servidor" }, 202);
    }
    if (url.endsWith("/resultado")) {
      return resultado;
    }
    return json(estados[Math.min(consulta++, estados.length - 1)]);
  });
  vi.stubGlobal("fetch", falso);
  return falso;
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

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("consultarEstado: el aviso del resultado", () => {
  it("lee el aviso de un trabajo terminado", async () => {
    servidorFalso([estado("terminado", { aviso: "original-devuelto" })]);
    expect(await consultarEstado(ID)).toEqual({
      estado: "terminado",
      donde: "servidor",
      progreso: null,
      aviso: "original-devuelto",
    });
  });

  it("sin aviso (o sin el campo) es null", async () => {
    servidorFalso([{ estado: "terminado", donde: "servidor", progreso: null }]);
    expect(await consultarEstado(ID)).toMatchObject({ aviso: null });
  });

  it.each(["aviso-inventado", "__proto__", 3, { aviso: 1 }])(
    "un aviso desconocido (%o) no se acepta",
    async (aviso) => {
      servidorFalso([estado("terminado", { aviso })]);
      expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
    },
  );
});

describe("ejecutarEnServidor", () => {
  it("crea el trabajo, pregunta hasta que termina y descarga el resultado", async () => {
    const falso = servidorFalso([
      estado("en-cola"),
      estado("procesando", { progreso: 0.4 }),
      estado("terminado"),
    ]);
    const etapas: EtapaServidor[] = [];
    const progresos: number[] = [];
    const pdf = crearPdfDePrueba({ nombre: "mi informe secreto.pdf" });

    const resultado = await ejecutarEnServidor(
      comprimir,
      [pdf],
      { nivel: "alta" },
      {
        intervaloMs: 1,
        avisarEtapa: (etapa) => etapas.push(etapa),
        avisarProgreso: (fraccion) => progresos.push(fraccion),
      },
    );

    expect(resultado.nombre).toBe("comprimido.pdf");
    expect(resultado.datos.type).toBe("application/pdf");
    expect(new Uint8Array(await resultado.datos.arrayBuffer())).toEqual(
      PDF_RESULTADO,
    );
    expect(resultado.aviso).toBeUndefined();
    expect(etapas).toEqual([
      "subiendo",
      "en-cola",
      "procesando",
      "descargando",
    ]);
    expect(progresos).toEqual([0.4]);
    const urls = falso.mock.calls.map(([url]) => url);
    expect(urls).toEqual([
      "/api/trabajos?herramienta=comprimir",
      `/api/trabajos/${ID}`,
      `/api/trabajos/${ID}`,
      `/api/trabajos/${ID}`,
      `/api/trabajos/${ID}/resultado`,
    ]);
    const [, init] = falso.mock.calls[0];
    expect(init?.body).toBe(pdf);
    expect(new Headers(init?.headers).get("X-Navaja-Opciones")).toBe(
      '{"nivel":"alta"}',
    );
    for (const [url, init] of falso.mock.calls) {
      expect(url).not.toContain("informe");
      expect(JSON.stringify(init?.headers ?? {})).not.toContain("informe");
    }
  });

  it("pasa el aviso del estado al resultado", async () => {
    servidorFalso([estado("terminado", { aviso: "original-devuelto" })], {
      resultado: descarga("original.pdf"),
    });
    const resultado = await ejecutarEnServidor(
      comprimir,
      [crearPdfDePrueba()],
      { nivel: "media" },
      { intervaloMs: 1 },
    );
    expect(resultado.nombre).toBe("original.pdf");
    expect(resultado.aviso).toBe("original-devuelto");
  });

  it("un trabajo que acaba en error falla con su código", async () => {
    servidorFalso([
      estado("procesando"),
      estado("error", { codigo: "tiempo-agotado" }),
    ]);
    expect(
      await codigoDe(
        ejecutarEnServidor(
          comprimir,
          [crearPdfDePrueba()],
          comprimir.opcionesPorDefecto,
          {
            intervaloMs: 1,
          },
        ),
      ),
    ).toBe("tiempo-agotado");
  });

  it("si el trabajo ya no existe, falla con «trabajo-no-encontrado»", async () => {
    // Caducado en la cola: la consulta ya no lo encuentra.
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) =>
        init?.method === "POST"
          ? json({ id: ID, estado: "en-cola", donde: "servidor" }, 202)
          : json({ codigo: "trabajo-no-encontrado" }, 404),
      ),
    );
    expect(
      await codigoDe(
        ejecutarEnServidor(
          comprimir,
          [crearPdfDePrueba()],
          comprimir.opcionesPorDefecto,
        ),
      ),
    ).toBe("trabajo-no-encontrado");
  });

  it("valida la entrada antes de subir nada", async () => {
    const falso = servidorFalso([estado("terminado")]);
    const disfrazado = new File([new Uint8Array([0x4d, 0x5a])], "virus.pdf", {
      type: "application/pdf",
    });
    expect(
      await codigoDe(
        ejecutarEnServidor(
          comprimir,
          [disfrazado],
          comprimir.opcionesPorDefecto,
        ),
      ),
    ).toBe("no-es-pdf");
    expect(
      await codigoDe(
        ejecutarEnServidor(comprimir, [], comprimir.opcionesPorDefecto),
      ),
    ).toBe("sin-archivos");
    expect(falso).not.toHaveBeenCalled();
  });

  it("unas opciones que no son un objeto no salen del navegador", async () => {
    const falso = servidorFalso([estado("terminado")]);
    const rara: HerramientaServidor<unknown> = {
      ficha: comprimir.ficha,
      opcionesPorDefecto: "nivel=alta",
    };
    expect(
      await codigoDe(
        ejecutarEnServidor(rara, [crearPdfDePrueba()], "nivel=alta"),
      ),
    ).toBe("opciones-no-validas");
    expect(falso).not.toHaveBeenCalled();
  });

  it("espera el intervalo entre consultas", async () => {
    vi.useFakeTimers();
    const falso = servidorFalso([estado("en-cola"), estado("terminado")]);
    const promesa = ejecutarEnServidor(
      comprimir,
      [crearPdfDePrueba()],
      comprimir.opcionesPorDefecto,
    );
    await vi.advanceTimersByTimeAsync(0);
    const consultas = () =>
      falso.mock.calls.filter(([url]) => url === `/api/trabajos/${ID}`).length;
    expect(consultas()).toBe(1);
    await vi.advanceTimersByTimeAsync(INTERVALO_CONSULTA_MS - 10);
    expect(consultas()).toBe(1);
    await vi.advanceTimersByTimeAsync(20);
    await promesa;
    expect(consultas()).toBe(2);
  });

  it("al cancelar mientras espera deja de preguntar y falla con «cancelado»", async () => {
    const falso = servidorFalso([estado("en-cola")]);
    const controlador = new AbortController();
    const promesa = ejecutarEnServidor(
      comprimir,
      [crearPdfDePrueba()],
      comprimir.opcionesPorDefecto,
      { senal: controlador.signal, intervaloMs: 200 },
    );
    await vi.waitFor(() =>
      expect(falso.mock.calls.length).toBeGreaterThanOrEqual(2),
    );
    controlador.abort();
    expect(await codigoDe(promesa)).toBe("cancelado");
    const llamadas = falso.mock.calls.length;
    await new Promise((resolver) => setTimeout(resolver, 80));
    expect(falso.mock.calls.length).toBe(llamadas);
    // Y pide al servidor que lo pare y lo borre, una sola vez.
    const borrados = falso.mock.calls.filter(
      ([, init]) => init?.method === "DELETE",
    );
    expect(borrados).toHaveLength(1);
    expect(borrados[0][0]).toBe(`/api/trabajos/${ID}`);
    expect(borrados[0][1]).toMatchObject({ keepalive: true });
  });

  it("si termina bien no pide borrar nada", async () => {
    const falso = servidorFalso([estado("terminado")]);
    const controlador = new AbortController();
    await ejecutarEnServidor(
      comprimir,
      [crearPdfDePrueba()],
      comprimir.opcionesPorDefecto,
      { senal: controlador.signal },
    );
    controlador.abort();
    expect(falso.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(
      false,
    );
  });

  it("cancelado antes de empezar no llama al servidor", async () => {
    const falso = servidorFalso([estado("terminado")]);
    const controlador = new AbortController();
    controlador.abort();
    expect(
      await codigoDe(
        ejecutarEnServidor(
          comprimir,
          [crearPdfDePrueba()],
          comprimir.opcionesPorDefecto,
          {
            senal: controlador.signal,
          },
        ),
      ),
    ).toBe("cancelado");
    expect(falso).not.toHaveBeenCalled();
  });
});
