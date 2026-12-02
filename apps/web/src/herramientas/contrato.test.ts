import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { textos } from "@/textos/es";
import {
  type CodigoError,
  ErrorHerramienta,
  ejecutarHerramienta,
  esDeNavegador,
  etiquetaPrivacidad,
  type HerramientaNavegador,
  type HerramientaServidor,
  type IdHerramienta,
  mensajeDeError,
  textosDeHerramienta,
} from "./contrato";
import { crearPdfDePrueba } from "./pruebas/pdf-de-prueba";
import { herramientas, obtenerHerramienta } from "./registro";

beforeAll(async () => {
  // La primera carga del motor de unir (pdf-lib) tarda: que no cuente en la
  // primera prueba que une, que con todos los archivos en paralelo pasaba de 5 s.
  await import("./unir/protocolo");
}, 120_000);

const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

/** Espera que la promesa falle con un `ErrorHerramienta` del código indicado. */
async function esperarError(
  promesa: Promise<unknown>,
  codigo: CodigoError,
): Promise<ErrorHerramienta> {
  const error = await promesa.then(
    () => undefined,
    (motivo: unknown) => motivo,
  );
  expect(error).toBeInstanceOf(ErrorHerramienta);
  expect((error as ErrorHerramienta).codigo).toBe(codigo);
  return error as ErrorHerramienta;
}

function esEnteroPositivo(valor: number): boolean {
  return Number.isInteger(valor) && valor > 0;
}

/** PDF válidos de relleno para completar el mínimo de archivos. */
function pdfs(cantidad: number): File[] {
  return Array.from({ length: Math.max(cantidad, 0) }, (_, i) =>
    crearPdfDePrueba({ nombre: `prueba-${i}.pdf` }),
  );
}

describe("registro", () => {
  it("tiene al menos una herramienta", () => {
    expect(herramientas.length).toBeGreaterThan(0);
  });

  it("los ids no se repiten", () => {
    const ids = herramientas.map((herramienta) => herramienta.ficha.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("obtenerHerramienta encuentra por id y devuelve undefined si no existe", () => {
    for (const herramienta of herramientas) {
      expect(obtenerHerramienta(herramienta.ficha.id)).toBe(herramienta);
    }
    expect(obtenerHerramienta("no-existe")).toBeUndefined();
  });
});

describe.each(
  herramientas.map(
    (herramienta) => [herramienta.ficha.id, herramienta] as const,
  ),
)("contrato común: %s", (id, herramienta) => {
  const { ficha } = herramienta;

  it("el id es un slug en kebab-case", () => {
    expect(id).toMatch(SLUG);
  });

  it("tiene nombre y descripción en es.ts", () => {
    const { nombre, descripcion } = textosDeHerramienta(id);
    expect(nombre.trim()).toBeTruthy();
    expect(descripcion.trim()).toBeTruthy();
  });

  it("entrada y límites son enteros positivos y coherentes", () => {
    expect(esEnteroPositivo(ficha.entrada.minimoArchivos)).toBe(true);
    expect(esEnteroPositivo(ficha.entrada.maximoArchivos)).toBe(true);
    expect(esEnteroPositivo(ficha.limites.tamanoMaximoBytes)).toBe(true);
    expect(esEnteroPositivo(ficha.limites.paginasMaximas)).toBe(true);
    expect(ficha.entrada.minimoArchivos).toBeLessThanOrEqual(
      ficha.entrada.maximoArchivos,
    );
  });

  it("tiene etiqueta de privacidad", () => {
    expect(etiquetaPrivacidad(ficha.donde).trim()).toBeTruthy();
  });
});

describe.each(
  herramientas
    .filter(esDeNavegador)
    .map((herramienta) => [herramienta.ficha.id, herramienta] as const),
)("contrato de navegador: %s", (_id, herramienta) => {
  const { ficha, opcionesPorDefecto } = herramienta;

  it("sin archivos falla con sin-archivos", async () => {
    await esperarError(
      ejecutarHerramienta(herramienta, [], opcionesPorDefecto),
      "sin-archivos",
    );
  });

  it("por debajo del mínimo falla con sin-archivos", async () => {
    await esperarError(
      ejecutarHerramienta(
        herramienta,
        pdfs(ficha.entrada.minimoArchivos - 1),
        opcionesPorDefecto,
      ),
      "sin-archivos",
    );
  });

  it("con más archivos del máximo falla con demasiados-archivos", async () => {
    await esperarError(
      ejecutarHerramienta(
        herramienta,
        pdfs(ficha.entrada.maximoArchivos + 1),
        opcionesPorDefecto,
      ),
      "demasiados-archivos",
    );
  });

  it("un ejecutable renombrado a .pdf falla con no-es-pdf", async () => {
    const falso = new File(
      [new Uint8Array([0x4d, 0x5a, 0x90, 0x00, 0x03, 0x00])],
      "virus.pdf",
      { type: "application/pdf" },
    );
    await esperarError(
      ejecutarHerramienta(
        herramienta,
        [falso, ...pdfs(ficha.entrada.minimoArchivos - 1)],
        opcionesPorDefecto,
      ),
      "no-es-pdf",
    );
  });

  it("un PDF un byte por encima del límite falla con demasiado-grande", async () => {
    const grande = crearPdfDePrueba({
      nombre: "grande.pdf",
      tamano: ficha.limites.tamanoMaximoBytes + 1,
    });
    expect(grande.size).toBe(ficha.limites.tamanoMaximoBytes + 1);
    await esperarError(
      ejecutarHerramienta(
        herramienta,
        [grande, ...pdfs(ficha.entrada.minimoArchivos - 1)],
        opcionesPorDefecto,
      ),
      "demasiado-grande",
    );
  });

  it("con un PDF válido devuelve un resultado", async () => {
    const resultado = await ejecutarHerramienta(
      herramienta,
      pdfs(ficha.entrada.minimoArchivos),
      opcionesPorDefecto,
    );
    expect(resultado.nombre).not.toBe("");
    expect(resultado.datos.type).not.toBe("");
    expect(resultado.datos.size).toBeGreaterThan(0);
  });
});

describe("ejecutarHerramienta", () => {
  const fichaBase = {
    // Id falso a propósito: estas herramientas no se registran ni tienen textos.
    id: "falsa" as IdHerramienta,
    entrada: { minimoArchivos: 1, maximoArchivos: 1 },
    limites: { tamanoMaximoBytes: 1024, paginasMaximas: 1 },
  } as const;

  it("envuelve los errores inesperados en desconocido", async () => {
    const rota: HerramientaNavegador<null> = {
      ficha: { ...fichaBase, donde: "navegador" },
      opcionesPorDefecto: null,
      ejecutar: () => Promise.reject(new TypeError("fallo interno")),
    };
    const error = await esperarError(
      ejecutarHerramienta(rota, [crearPdfDePrueba()], null),
      "desconocido",
    );
    expect(error.message).toBe(textos.errores.desconocido);
    expect(error.cause).toBeInstanceOf(TypeError);
  });

  it("deja pasar los ErrorHerramienta de la propia herramienta", async () => {
    const herramienta: HerramientaNavegador<null> = {
      ficha: { ...fichaBase, donde: "navegador" },
      opcionesPorDefecto: null,
      ejecutar: () => Promise.reject(new ErrorHerramienta("no-es-pdf")),
    };
    await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba()], null),
      "no-es-pdf",
    );
  });

  describe("con una herramienta de servidor", () => {
    afterEach(() => {
      vi.unstubAllGlobals();
    });

    it("la pasa a ejecutarEnServidor, que la sube a /api/trabajos", async () => {
      const urls: string[] = [];
      vi.stubGlobal("fetch", async (url: string) => {
        urls.push(url);
        throw new TypeError("Sin red");
      });
      const deServidor: HerramientaServidor<Record<string, never>> = {
        ficha: { ...fichaBase, donde: "servidor" },
        opcionesPorDefecto: {},
      };
      await esperarError(
        ejecutarHerramienta(deServidor, [crearPdfDePrueba()], {}),
        "desconocido",
      );
      expect(urls).toHaveLength(1);
      expect(urls[0]).toMatch(/^\/api\/trabajos\?herramienta=/);
    });

    it("cancelada antes de empezar no llega a pedir nada", async () => {
      const pedir = vi.fn();
      vi.stubGlobal("fetch", pedir);
      const controlador = new AbortController();
      controlador.abort();
      const deServidor: HerramientaServidor<Record<string, never>> = {
        ficha: { ...fichaBase, donde: "servidor" },
        opcionesPorDefecto: {},
      };
      await esperarError(
        ejecutarHerramienta(
          deServidor,
          [crearPdfDePrueba()],
          {},
          {
            senal: controlador.signal,
          },
        ),
        "cancelado",
      );
      expect(pedir).not.toHaveBeenCalled();
    });
  });

  it("con tope total, los archivos que juntos pasan de él fallan sin ejecutar", async () => {
    let ejecutada = false;
    const herramienta: HerramientaNavegador<null> = {
      ficha: {
        ...fichaBase,
        donde: "navegador",
        entrada: { minimoArchivos: 1, maximoArchivos: 3 },
        limites: {
          tamanoMaximoBytes: 1024,
          tamanoTotalMaximoBytes: 1500,
          paginasMaximas: 1,
        },
      },
      opcionesPorDefecto: null,
      ejecutar: () => {
        ejecutada = true;
        return Promise.reject(new Error("no debería ejecutarse"));
      },
    };
    const pdf = () => crearPdfDePrueba({ tamano: 800 });
    await esperarError(
      ejecutarHerramienta(herramienta, [pdf(), pdf()], null),
      "total-demasiado-grande",
    );
    expect(ejecutada).toBe(false);
  });

  it("valida la entrada antes de ejecutar", async () => {
    let ejecutada = false;
    const herramienta: HerramientaNavegador<null> = {
      ficha: { ...fichaBase, donde: "navegador" },
      opcionesPorDefecto: null,
      ejecutar: () => {
        ejecutada = true;
        return Promise.reject(new Error("no debería ejecutarse"));
      },
    };
    await esperarError(
      ejecutarHerramienta(herramienta, [], null),
      "sin-archivos",
    );
    expect(ejecutada).toBe(false);
  });

  it("cada código de error tiene su mensaje en es.ts", () => {
    const codigos: CodigoError[] = [
      "sin-archivos",
      "demasiados-archivos",
      "no-es-pdf",
      "demasiado-grande",
      "total-demasiado-grande",
      "demasiadas-paginas",
      "pdf-protegido",
      "pdf-danado",
      "sin-paginas",
      "pdf-escaneado",
      "sin-memoria",
      "cancelado",
      "desconocido",
    ];
    for (const codigo of codigos) {
      expect(new ErrorHerramienta(codigo).message).toBe(textos.errores[codigo]);
    }
  });

  it("si el navegador se queda sin memoria, sin-memoria en vez de desconocido", async () => {
    const sinMemoria: HerramientaNavegador<null> = {
      ficha: { ...fichaBase, donde: "navegador" },
      opcionesPorDefecto: null,
      ejecutar: () =>
        Promise.reject(new RangeError("Array buffer allocation failed")),
    };
    const error = await esperarError(
      ejecutarHerramienta(sinMemoria, [crearPdfDePrueba()], null),
      "sin-memoria",
    );
    expect(error.cause).toBeInstanceOf(RangeError);
  });

  it("un RangeError que no es de memoria sigue siendo desconocido", async () => {
    const pilaHonda: HerramientaNavegador<null> = {
      ficha: { ...fichaBase, donde: "navegador" },
      opcionesPorDefecto: null,
      ejecutar: () =>
        Promise.reject(new RangeError("Maximum call stack size exceeded")),
    };
    await esperarError(
      ejecutarHerramienta(pilaHonda, [crearPdfDePrueba()], null),
      "desconocido",
    );
  });
});

describe("mensajeDeError", () => {
  const nombres = ["a.pdf", "con clave.pdf"];

  it("si otro archivo se llama igual, añade la posición del que falla", () => {
    const repetidos = ["doc.pdf", "otro.pdf", "doc.pdf"];
    const mensaje = mensajeDeError(
      new ErrorHerramienta("pdf-danado", { archivo: 2 }),
      repetidos,
    );
    expect(mensaje).toBe(textos.erroresDeArchivo["pdf-danado"]("doc.pdf", 3));
    expect(mensaje).toContain("3.º");
    // Un nombre que no se repite no lleva posición.
    expect(
      mensajeDeError(
        new ErrorHerramienta("pdf-danado", { archivo: 1 }),
        repetidos,
      ),
    ).toBe(textos.erroresDeArchivo["pdf-danado"]("otro.pdf"));
  });

  it("aísla el nombre para que un carácter de derecha a izquierda no invierta el resto", () => {
    const nombre = "factura\u202Efdp.exe";
    const mensaje = mensajeDeError(
      new ErrorHerramienta("pdf-danado", { archivo: 0 }),
      [nombre, "b.pdf"],
    );
    expect(mensaje).toContain(`\u2068${nombre}\u2069`);
  });

  it("nombra el archivo cuando el error dice cuál es y hay texto para ello", () => {
    expect(
      mensajeDeError(
        new ErrorHerramienta("pdf-protegido", { archivo: 1 }),
        nombres,
      ),
    ).toBe(textos.erroresDeArchivo["pdf-protegido"]("con clave.pdf"));
    expect(
      mensajeDeError(
        new ErrorHerramienta("pdf-danado", { archivo: 0 }),
        nombres,
      ),
    ).toBe(textos.erroresDeArchivo["pdf-danado"]("a.pdf"));
  });

  it("sin archivo, o con una posición que no está en la lista, da el mensaje general", () => {
    for (const archivo of [undefined, 2, -1]) {
      expect(
        mensajeDeError(
          new ErrorHerramienta("pdf-danado", { archivo }),
          nombres,
        ),
      ).toBe(textos.errores["pdf-danado"]);
    }
  });

  it("un código sin texto con nombre da el general aunque traiga archivo", () => {
    expect(
      mensajeDeError(
        new ErrorHerramienta("sin-memoria", { archivo: 0 }),
        nombres,
      ),
    ).toBe(textos.errores["sin-memoria"]);
  });

  it("lo que no es un ErrorHerramienta da desconocido", () => {
    expect(mensajeDeError(new Error("CONTENIDO-SECRETO"), nombres)).toBe(
      textos.errores.desconocido,
    );
  });

  it("el nombre solo va en el texto para la interfaz, no en el error", () => {
    const error = new ErrorHerramienta("pdf-protegido", { archivo: 1 });
    expect(error.archivo).toBe(1);
    expect(error.message).toBe(textos.errores["pdf-protegido"]);
    expect(JSON.stringify({ ...error, mensaje: error.message })).not.toContain(
      "con clave",
    );
  });

  it("cada texto con nombre tiene su mensaje general", () => {
    for (const codigo of Object.keys(textos.erroresDeArchivo)) {
      expect(textos.errores).toHaveProperty(codigo);
    }
  });
});

describe("comprobación del resultado", () => {
  const ficha = {
    id: "falsa" as IdHerramienta,
    donde: "navegador",
    entrada: { minimoArchivos: 1, maximoArchivos: 1 },
    limites: { tamanoMaximoBytes: 1024, paginasMaximas: 1 },
  } as const;

  const queDevuelve = (resultado: unknown): HerramientaNavegador<null> => ({
    ficha,
    opcionesPorDefecto: null,
    ejecutar: () => Promise.resolve(resultado as never),
  });

  it.each([
    ["undefined", undefined],
    ["un Blob suelto", new Blob(["x"], { type: "application/pdf" })],
    [
      "un nombre vacío",
      { nombre: " ", datos: new Blob(["x"], { type: "application/pdf" }) },
    ],
    [
      "datos vacíos",
      { nombre: "a.pdf", datos: new Blob([], { type: "application/pdf" }) },
    ],
    ["datos sin tipo", { nombre: "a.pdf", datos: new Blob(["x"]) }],
    ["datos que no son Blob", { nombre: "a.pdf", datos: "x" }],
  ])("rechaza %s con desconocido", async (_caso, resultado) => {
    await esperarError(
      ejecutarHerramienta(queDevuelve(resultado), [crearPdfDePrueba()], null),
      "desconocido",
    );
  });
});

describe("cancelación", () => {
  const ficha = {
    id: "falsa" as IdHerramienta,
    donde: "navegador",
    entrada: { minimoArchivos: 1, maximoArchivos: 1 },
    limites: { tamanoMaximoBytes: 1024, paginasMaximas: 1 },
  } as const;

  it("con la señal ya abortada falla con cancelado sin ejecutar", async () => {
    let ejecutada = false;
    const herramienta: HerramientaNavegador<null> = {
      ficha,
      opcionesPorDefecto: null,
      ejecutar: () => {
        ejecutada = true;
        return Promise.reject(new Error("no debería ejecutarse"));
      },
    };
    const controlador = new AbortController();
    controlador.abort();
    await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba()], null, {
        senal: controlador.signal,
      }),
      "cancelado",
    );
    expect(ejecutada).toBe(false);
  });

  it("si se aborta durante la ejecución, cualquier rechazo es cancelado", async () => {
    const controlador = new AbortController();
    const herramienta: HerramientaNavegador<null> = {
      ficha,
      opcionesPorDefecto: null,
      ejecutar: () => {
        controlador.abort();
        return Promise.reject(new Error("se cortó a medias"));
      },
    };
    const error = await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba()], null, {
        senal: controlador.signal,
      }),
      "cancelado",
    );
    expect(error.message).toBe(textos.errores.cancelado);
  });

  it("un AbortError de la herramienta es cancelado aunque no haya señal", async () => {
    const herramienta: HerramientaNavegador<null> = {
      ficha,
      opcionesPorDefecto: null,
      ejecutar: () =>
        Promise.reject(new DOMException("abortado", "AbortError")),
    };
    await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba()], null),
      "cancelado",
    );
  });
});

describe("pdf de prueba", () => {
  it("empieza por %PDF- y acaba en %%EOF", async () => {
    const texto = await crearPdfDePrueba().text();
    expect(texto.startsWith("%PDF-1.4\n")).toBe(true);
    expect(texto.trimEnd().endsWith("%%EOF")).toBe(true);
  });

  it("la tabla xref apunta a cada objeto", async () => {
    const texto = await crearPdfDePrueba({ tamano: 5000 }).text();
    const inicioXref = Number(/startxref\n(\d+)\n/.exec(texto)?.[1]);
    expect(texto.slice(inicioXref).startsWith("xref\n")).toBe(true);
    const offsets = [...texto.matchAll(/^(\d{10}) 00000 n $/gm)].map((m) =>
      Number(m[1]),
    );
    expect(offsets).toHaveLength(3);
    offsets.forEach((offset, i) => {
      expect(texto.slice(offset).startsWith(`${i + 1} 0 obj\n`)).toBe(true);
    });
  });

  it.each([400, 1000, 1001, 99_999, 100_000, 100_001])(
    "se puede rellenar hasta %i bytes exactos",
    (tamano) => {
      expect(crearPdfDePrueba({ tamano }).size).toBe(tamano);
    },
  );
});
