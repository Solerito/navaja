import { afterEach, describe, expect, it, vi } from "vitest";
import { type CodigoError, ErrorHerramienta } from "@/herramientas/contrato";
import {
  consultarEstado,
  crearTrabajo,
  descargarResultado,
  traducirCodigo,
  traducirDonde,
} from "./cliente-api";

/**
 * Respuestas del servidor (o de lo que haya delante) que el cliente no debe
 * aceptar: códigos y `donde` desconocidos, cuerpos que no son JSON, ids que
 * no tienen la forma de un id y cabeceras de descarga trucadas.
 */

const ID = `${"b".repeat(40)}_-1`;
const HERRAMIENTA = "ejemplo-navegador";

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

function crudo(cuerpo: string, estado: number, tipo = "text/html"): Response {
  return new Response(cuerpo, {
    status: estado,
    headers: { "Content-Type": tipo },
  });
}

function simularFetch(respuesta: () => Response) {
  const falso = vi.fn(async (_url: string, _init?: RequestInit) => respuesta());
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
});

describe("códigos que el servidor puede mandar pero la web no explica", () => {
  it.each([
    "trabajo-no-terminado",
    "tipo-no-admitido",
    "herramienta-no-encontrada",
    "NO-ES-PDF",
    " no-es-pdf",
    "no-es-pdf ",
    "no_es_pdf",
    "noEsPdf",
    "no-es-pdf\n",
    "hasOwnProperty",
    "valueOf",
    ["no-es-pdf"],
    true,
    0,
  ])("%o es «desconocido»", (valor) => {
    expect(traducirCodigo(valor)).toBe("desconocido");
  });

  it.each([
    "Servidor",
    " servidor",
    "servidor\n",
    "servidor_ia",
    "ia",
    "constructor",
    ["servidor"],
    { donde: "servidor" },
    undefined,
  ])("el `donde` %o no se acepta", (valor) => {
    expect(traducirDonde(valor)).toBeNull();
  });

  it("una clave `__proto__` en el JSON no cuela un código", async () => {
    simularFetch(() =>
      crudo('{"__proto__": {"codigo": "cola-llena"}}', 503, "application/json"),
    );
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("un 409 de un trabajo sin terminar es «desconocido»", async () => {
    simularFetch(() => json({ codigo: "trabajo-no-terminado" }, 409));
    expect(await codigoDe(descargarResultado(ID))).toBe("desconocido");
  });
});

describe("respuestas de error que no son del servidor", () => {
  it.each([
    [502, "<!doctype html><title>Error</title>"],
    [503, "<!doctype html><title>Error</title>"],
    [404, "<!doctype html><h1>404</h1>"],
    [500, "Internal Server Error"],
    [429, ""],
  ])("un %i con HTML o texto es «desconocido»", async (estado, cuerpo) => {
    simularFetch(() => crudo(cuerpo, estado));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("el 413 con la página de error de Caddy es «demasiado-grande»", async () => {
    simularFetch(() => crudo("<!doctype html><title>413</title>", 413));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "demasiado-grande",
    );
  });

  it("un 413 con un código desconocido no se convierte en «demasiado-grande»", async () => {
    simularFetch(() => json({ codigo: "otra-cosa" }, 413));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("el `{detail}` de FastAPI para una ruta que no existe es «desconocido»", async () => {
    simularFetch(() => json({ detail: "Not Found" }, 404));
    expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
  });
});

describe("respuestas correctas en forma pero con datos raros", () => {
  it.each([
    `${ID}\n`,
    ` ${ID}`,
    `${ID.slice(0, 42)}/`,
    `${ID.slice(0, 42)}.`,
    "a".repeat(44),
    "",
  ])("crearTrabajo rechaza el id %o", async (id) => {
    simularFetch(() => json({ id, estado: "en-cola", donde: "servidor" }, 202));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("crearTrabajo con un 2xx sin cuerpo es «desconocido»", async () => {
    simularFetch(() => new Response(null, { status: 204 }));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("un estado de error con `donde` desconocido es «desconocido»", async () => {
    simularFetch(() =>
      json({ estado: "error", donde: "navegador", codigo: "no-es-pdf" }),
    );
    expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
  });

  it("un estado de error sin código es un error «desconocido»", async () => {
    simularFetch(() => json({ estado: "error", donde: "servidor" }));
    expect(await consultarEstado(ID)).toEqual({
      estado: "error",
      donde: "servidor",
      codigo: "desconocido",
    });
  });

  it("un estado de error con el código «cancelado» no se acepta", async () => {
    simularFetch(() =>
      json({ estado: "error", donde: "servidor", codigo: "cancelado" }),
    );
    const estado = await consultarEstado(ID);
    expect(estado.estado === "error" && estado.codigo).toBe("desconocido");
  });

  it.each(["ERROR", "terminado ", "cancelado", "__proto__", 3])(
    "el estado %o es «desconocido»",
    async (valor) => {
      simularFetch(() => json({ estado: valor, donde: "servidor" }));
      expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
    },
  );

  it("un estado con JSON roto es «desconocido»", async () => {
    simularFetch(() =>
      crudo('{"estado": "terminado"', 200, "application/json"),
    );
    expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
  });
});

describe("descargas con cabeceras trucadas", () => {
  function archivo(cabeceras: Record<string, string>) {
    return new Response("%PDF-1.4", { status: 200, headers: cabeceras });
  }

  it.each([
    ["application/pdf", 'attachment; filename="copia.pdf"; filename*=x'],
    ["application/pdf", 'attachment; filename="copia.pdf\\"'],
    ["application/pdf", 'attachment; filename="copia"'],
    ["application/pdf", 'attachment; filename="copia.pdf.exe "'],
    ["application/pdf", 'attachment; filename="-copia.pdf"'],
    ["application/pdf", 'attachment; filename="copia..pdf"'],
    ["application/pdf", 'attachment; filename="c:copia.pdf"'],
    ["application/pdf", 'ATTACHMENT; filename="copia.pdf"'],
    ["application/pdfx", 'attachment; filename="copia.pdf"'],
    ["image/svg+xml", 'attachment; filename="copia.svg"'],
    ["", 'attachment; filename="copia.pdf"'],
  ])("rechaza el tipo %o con %o", async (tipo, disposicion) => {
    simularFetch(() =>
      archivo({ "Content-Type": tipo, "Content-Disposition": disposicion }),
    );
    expect(await codigoDe(descargarResultado(ID))).toBe("desconocido");
  });

  it("rechaza una descarga sin Content-Disposition", async () => {
    simularFetch(() => archivo({ "Content-Type": "application/pdf" }));
    expect(await codigoDe(descargarResultado(ID))).toBe("desconocido");
  });

  it("acepta el tipo en mayúsculas y lo devuelve normalizado", async () => {
    simularFetch(() =>
      archivo({
        "Content-Type": "Application/PDF",
        "Content-Disposition": 'attachment; filename="copia.pdf"',
      }),
    );
    expect((await descargarResultado(ID)).datos.type).toBe("application/pdf");
  });

  it.each(["../salud", `${ID}/../x`, `${ID}?x=1`])(
    "no pide la descarga con el id %o",
    async (id) => {
      const falso = simularFetch(() => json({}));
      expect(await codigoDe(descargarResultado(id))).toBe("desconocido");
      expect(falso).not.toHaveBeenCalled();
    },
  );
});
