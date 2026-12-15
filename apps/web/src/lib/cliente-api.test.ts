import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type CodigoError, ErrorHerramienta } from "@/herramientas/contrato";
import { textos } from "@/textos/es";
import {
  consultarEstado,
  crearTrabajo,
  descargarResultado,
  jsonEnAscii,
  traducirCodigo,
  traducirDonde,
} from "./cliente-api";

const ID = `${"a".repeat(40)}_-9`;
// Cualquier id del registro sirve para el cliente; se usa una de servidor.
const HERRAMIENTA = "comprimir";

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

function simularFetch(respuesta: Response | (() => Promise<Response>)) {
  const falso = vi.fn(async (_url: string, _init?: RequestInit) =>
    typeof respuesta === "function" ? respuesta() : respuesta,
  );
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

describe("traducir lo que manda el servidor", () => {
  it.each([
    "sin-archivos",
    "no-es-pdf",
    "demasiado-grande",
    "demasiadas-paginas",
    "pdf-protegido",
    "pdf-danado",
    "sin-paginas",
    "pdf-escaneado",
    "opciones-no-validas",
    "ia-no-disponible",
    "ia-cupo-agotado",
    "ia-respuesta-no-valida",
    "tiempo-agotado",
    "subida-lenta",
    "cola-llena",
    "trabajo-no-encontrado",
  ] as const)("acepta %s", (codigo) => {
    expect(traducirCodigo(codigo)).toBe(codigo);
    expect(textos.errores[codigo]).toBeTruthy();
  });

  it("acepta todos los códigos de error de las herramientas del servidor", () => {
    const tipos = readFileSync(
      join(
        import.meta.dirname,
        "../../../api/src/navaja_api/herramientas/tipos.py",
      ),
      "utf8",
    );
    const cuerpo = /^CodigoError = Literal\[([^\]]*)\]/m.exec(tipos)?.[1];
    const servidor = [...(cuerpo ?? "").matchAll(/"([^"]+)"/g)].map(
      (m) => m[1],
    );
    expect(servidor).toContain("pdf-protegido");
    for (const codigo of servidor) {
      expect(traducirCodigo(codigo), codigo).toBe(codigo);
    }
  });

  it.each([
    "PDF-PROTEGIDO",
    "pdf_danado",
    "pdf-dañado",
    "sin-paginas ",
    "demasiadas-páginas",
  ])("una variante de un código nuevo (%s) es «desconocido»", (valor) => {
    expect(traducirCodigo(valor)).toBe("desconocido");
  });

  it.each([
    "codigo-inventado",
    "cancelado",
    "herramienta-no-encontrada",
    "__proto__",
    "constructor",
    "toString",
    "",
    3,
    null,
    undefined,
    { codigo: "no-es-pdf" },
  ])("un código desconocido (%s) es «desconocido»", (valor) => {
    expect(traducirCodigo(valor)).toBe("desconocido");
  });

  it("solo acepta los `donde` del servidor", () => {
    expect(traducirDonde("servidor")).toBe("servidor");
    expect(traducirDonde("servidor-ia")).toBe("servidor-ia");
    for (const valor of ["navegador", "SERVIDOR", "__proto__", "", 1, null]) {
      expect(traducirDonde(valor)).toBeNull();
    }
  });
});

describe("crearTrabajo", () => {
  it("envía el PDF tal cual, la herramienta en la consulta y las opciones en una cabecera", async () => {
    const falso = simularFetch(
      json({ id: ID, estado: "en-cola", donde: "servidor" }, 202),
    );
    const archivo = new File(["%PDF-1.4"], "mi informe secreto.pdf", {
      type: "application/pdf",
    });

    const trabajo = await crearTrabajo(HERRAMIENTA, archivo, { nivel: "alto" });

    expect(trabajo).toEqual({ id: ID, donde: "servidor" });
    const [url, init] = falso.mock.calls[0];
    const consulta = new URL(url, "http://x").searchParams;
    expect(new URL(url, "http://x").pathname).toBe("/api/trabajos");
    expect([...consulta.keys()]).toEqual(["herramienta"]);
    expect(consulta.get("herramienta")).toBe(HERRAMIENTA);
    const cabeceras = new Headers(init?.headers);
    expect(JSON.parse(cabeceras.get("X-Navaja-Opciones") ?? "")).toEqual({
      nivel: "alto",
    });
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(archivo);
    expect(new Headers(init?.headers).get("Content-Type")).toBe(
      "application/pdf",
    );
    // El nombre del archivo no sale del navegador.
    expect(url).not.toContain("informe");
    expect(JSON.stringify(init?.headers)).not.toContain("informe");
  });

  it.each([
    [413, { codigo: "demasiado-grande" }, "demasiado-grande"],
    [503, { codigo: "cola-llena" }, "cola-llena"],
    [400, { codigo: "opciones-no-validas" }, "opciones-no-validas"],
    [404, { codigo: "herramienta-no-encontrada" }, "desconocido"],
    [500, { codigo: "codigo-inventado" }, "desconocido"],
    [500, { detail: "Internal Server Error" }, "desconocido"],
  ] as const)("un %i con %o es %s", async (estado, cuerpo, esperado) => {
    simularFetch(json(cuerpo, estado));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      esperado,
    );
  });

  it("un 413 de Caddy, sin cuerpo, es «demasiado-grande»", async () => {
    simularFetch(new Response(null, { status: 413 }));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "demasiado-grande",
    );
  });

  it("un 502 sin cuerpo es «desconocido»", async () => {
    simularFetch(new Response("", { status: 502 }));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it.each([
    { id: "../../salud", donde: "servidor" },
    { id: ID, donde: "navegador" },
    { id: ID },
    { id: 3, donde: "servidor" },
    [ID],
    "texto",
  ])("una respuesta rara (%o) es «desconocido»", async (cuerpo) => {
    simularFetch(json(cuerpo, 202));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("sin red es «desconocido»", async () => {
    simularFetch(() => Promise.reject(new TypeError("Failed to fetch")));
    expect(await codigoDe(crearTrabajo(HERRAMIENTA, new Blob(["x"])))).toBe(
      "desconocido",
    );
  });

  it("al cancelar es «cancelado»", async () => {
    const controlador = new AbortController();
    controlador.abort();
    simularFetch(() =>
      Promise.reject(new DOMException("Abortado", "AbortError")),
    );
    expect(
      await codigoDe(
        crearTrabajo(HERRAMIENTA, new Blob(["x"]), {}, controlador.signal),
      ),
    ).toBe("cancelado");
  });
});

describe("consultarEstado", () => {
  it("lee el estado y el progreso", async () => {
    const falso = simularFetch(
      json({
        estado: "procesando",
        donde: "servidor",
        progreso: 0.5,
        codigo: null,
      }),
    );
    expect(await consultarEstado(ID)).toEqual({
      estado: "procesando",
      donde: "servidor",
      progreso: 0.5,
    });
    expect(falso.mock.calls[0][0]).toBe(`/api/trabajos/${ID}`);
    expect(falso.mock.calls[0][1]?.cache).toBe("no-store");
  });

  it.each([null, -0.1, 1.5, Number.NaN, "0.5"])(
    "un progreso no válido (%s) es null",
    async (progreso) => {
      simularFetch(json({ estado: "en-cola", donde: "servidor", progreso }));
      const estado = await consultarEstado(ID);
      expect(estado.estado === "en-cola" && estado.progreso).toBeNull();
    },
  );

  it("traduce el código de un trabajo con error", async () => {
    simularFetch(
      json({ estado: "error", donde: "servidor", codigo: "tiempo-agotado" }),
    );
    expect(await consultarEstado(ID)).toEqual({
      estado: "error",
      donde: "servidor",
      codigo: "tiempo-agotado",
    });
  });

  it.each(["pdf-protegido", "pdf-danado", "demasiadas-paginas", "sin-paginas"])(
    "traduce el error de validación %s del estado",
    async (codigo) => {
      simularFetch(json({ estado: "error", donde: "servidor", codigo }));
      const estado = await consultarEstado(ID);
      expect(estado.estado === "error" && estado.codigo).toBe(codigo);
    },
  );

  it("acepta el aviso firma-invalidada y rechaza uno parecido", async () => {
    simularFetch(
      json({
        estado: "terminado",
        donde: "servidor",
        progreso: null,
        aviso: "firma-invalidada",
      }),
    );
    const estado = await consultarEstado(ID);
    expect(estado.estado === "terminado" && estado.aviso).toBe(
      "firma-invalidada",
    );
    simularFetch(
      json({ estado: "terminado", donde: "servidor", aviso: "firma-invalida" }),
    );
    expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
  });

  it("acepta el aviso paginas-escaneadas y el error pdf-escaneado", async () => {
    simularFetch(
      json({
        estado: "terminado",
        donde: "servidor",
        progreso: null,
        aviso: "paginas-escaneadas",
      }),
    );
    const estado = await consultarEstado(ID);
    expect(estado.estado === "terminado" && estado.aviso).toBe(
      "paginas-escaneadas",
    );
    simularFetch(
      json({ estado: "error", donde: "servidor", codigo: "pdf-escaneado" }),
    );
    const error = await consultarEstado(ID);
    expect(error.estado === "error" && error.codigo).toBe("pdf-escaneado");
  });

  it("un código de error desconocido en el estado es «desconocido»", async () => {
    simularFetch(
      json({ estado: "error", donde: "servidor", codigo: "/etc/passwd" }),
    );
    const estado = await consultarEstado(ID);
    expect(estado.estado === "error" && estado.codigo).toBe("desconocido");
  });

  it.each([
    { estado: "pausado", donde: "servidor" },
    { estado: "terminado", donde: "otro" },
    null,
  ])("un estado raro (%o) es «desconocido»", async (cuerpo) => {
    simularFetch(json(cuerpo));
    expect(await codigoDe(consultarEstado(ID))).toBe("desconocido");
  });

  it("un trabajo que ya no existe es «trabajo-no-encontrado»", async () => {
    simularFetch(json({ codigo: "trabajo-no-encontrado" }, 404));
    expect(await codigoDe(consultarEstado(ID))).toBe("trabajo-no-encontrado");
  });

  it.each(["../salud", "corto", `${ID}/resultado`, ""])(
    "no pide nada con un id no válido (%s)",
    async (id) => {
      const falso = simularFetch(json({}));
      expect(await codigoDe(consultarEstado(id))).toBe("desconocido");
      expect(falso).not.toHaveBeenCalled();
    },
  );
});

describe("descargarResultado", () => {
  function archivo(cabeceras: Record<string, string>, cuerpo = "%PDF-1.4") {
    return new Response(cuerpo, { status: 200, headers: cabeceras });
  }

  it("devuelve el nombre y los datos con su tipo", async () => {
    const falso = simularFetch(
      archivo({
        "Content-Type": "application/pdf",
        "Content-Disposition": 'attachment; filename="copia.pdf"',
      }),
    );
    const resultado = await descargarResultado(ID);
    expect(resultado.nombre).toBe("copia.pdf");
    expect(resultado.datos.type).toBe("application/pdf");
    expect(await resultado.datos.text()).toBe("%PDF-1.4");
    expect(falso.mock.calls[0][0]).toBe(`/api/trabajos/${ID}/resultado`);
  });

  it("acepta parámetros en el tipo", async () => {
    simularFetch(
      archivo({
        "Content-Type": "text/markdown; charset=utf-8",
        "Content-Disposition": 'attachment; filename="texto.md"',
      }),
    );
    expect((await descargarResultado(ID)).datos.type).toBe("text/markdown");
  });

  it.each([
    ["text/html", 'attachment; filename="copia.pdf"'],
    ["application/pdf", 'attachment; filename="../copia.pdf"'],
    ["application/pdf", 'attachment; filename="Mi Copia.pdf"'],
    ["application/pdf", 'inline; filename="copia.pdf"'],
    ["application/pdf", "attachment"],
  ])("rechaza %s con %s", async (tipo, disposicion) => {
    simularFetch(
      archivo({ "Content-Type": tipo, "Content-Disposition": disposicion }),
    );
    expect(await codigoDe(descargarResultado(ID))).toBe("desconocido");
  });

  it("rechaza un resultado vacío", async () => {
    simularFetch(
      archivo(
        {
          "Content-Type": "application/pdf",
          "Content-Disposition": 'attachment; filename="copia.pdf"',
        },
        "",
      ),
    );
    expect(await codigoDe(descargarResultado(ID))).toBe("desconocido");
  });

  it("un trabajo ya descargado es «trabajo-no-encontrado»", async () => {
    simularFetch(json({ codigo: "trabajo-no-encontrado" }, 404));
    expect(await codigoDe(descargarResultado(ID))).toBe(
      "trabajo-no-encontrado",
    );
  });
});

describe("opciones en la cabecera", () => {
  it("van en ASCII y el JSON se lee igual", () => {
    const opciones = { titulo: "Año ñ €", emoji: "😀", nivel: 2 };
    const texto = jsonEnAscii(opciones);
    expect(texto).toMatch(/^[\x20-\x7e]*$/);
    expect(JSON.parse(texto)).toEqual(opciones);
  });

  it("con caracteres no ASCII la cabecera se puede enviar", async () => {
    const falso = simularFetch(
      json({ id: ID, estado: "en-cola", donde: "servidor" }, 202),
    );
    await crearTrabajo(HERRAMIENTA, new Blob(["x"]), { titulo: "ñ" });
    // `Headers` lanza un TypeError con valores fuera de ISO-8859-1.
    const cabeceras = new Headers(falso.mock.calls[0][1]?.headers);
    expect(JSON.parse(cabeceras.get("X-Navaja-Opciones") ?? "")).toEqual({
      titulo: "ñ",
    });
  });

  it("sin opciones manda un objeto vacío", async () => {
    const falso = simularFetch(
      json({ id: ID, estado: "en-cola", donde: "servidor" }, 202),
    );
    await crearTrabajo(HERRAMIENTA, new Blob(["x"]));
    const cabeceras = new Headers(falso.mock.calls[0][1]?.headers);
    expect(cabeceras.get("X-Navaja-Opciones")).toBe("{}");
  });
});
