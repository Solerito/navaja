import {
  decodePDFRawStream,
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFName,
  PDFRawStream,
  PDFString,
} from "@cantoo/pdf-lib";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  type CodigoError,
  ErrorHerramienta,
  ejecutarHerramienta,
} from "../contrato";
import { crearPdfDePrueba } from "../pruebas/pdf-de-prueba";
import { unir } from ".";
import { atenderPeticion, type PeticionUnion } from "./protocolo";

afterEach(() => {
  vi.unstubAllGlobals();
  WorkerFalso.instancias = [];
});

/**
 * PDF con una página por ancho indicado. El ancho hace de marca: así se ve en
 * qué orden han quedado las páginas al unir.
 */
async function pdfConPaginas(
  anchos: readonly number[],
  nombre = "prueba.pdf",
): Promise<File> {
  const documento = await PDFDocument.create();
  for (const ancho of anchos) {
    documento.addPage([ancho, 500]);
  }
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

async function anchosDe(resultado: Blob): Promise<number[]> {
  const documento = await PDFDocument.load(await resultado.arrayBuffer());
  return documento.getPages().map((pagina) => pagina.getWidth());
}

async function codigoDeError(promesa: Promise<unknown>): Promise<CodigoError> {
  const error = await promesa.then(
    () => undefined,
    (motivo: unknown) => motivo,
  );
  expect(error).toBeInstanceOf(ErrorHerramienta);
  return (error as ErrorHerramienta).codigo;
}

/** Worker de mentira: atiende la petición en el mismo hilo con el protocolo real. */
class WorkerFalso extends EventTarget {
  static instancias: WorkerFalso[] = [];
  /**
   * - falla: muere sin haber dicho nada (no ha llegado a cargar).
   * - muere: dice que ha empezado y muere sin responder (sin memoria).
   */
  static modo: "normal" | "falla" | "muere" | "callado" = "normal";
  terminado = false;
  readonly opciones: WorkerOptions | undefined;

  constructor(_url: URL | string, opciones?: WorkerOptions) {
    super();
    this.opciones = opciones;
    WorkerFalso.instancias.push(this);
  }

  postMessage(peticion: PeticionUnion) {
    if (WorkerFalso.modo === "falla") {
      queueMicrotask(() => this.dispatchEvent(new Event("error")));
      return;
    }
    if (WorkerFalso.modo === "muere") {
      queueMicrotask(() => {
        this.dispatchEvent(
          new MessageEvent("message", { data: { tipo: "en-marcha" } }),
        );
        this.dispatchEvent(new Event("error", { cancelable: true }));
      });
      return;
    }
    if (WorkerFalso.modo === "callado") {
      return;
    }
    void atenderPeticion(peticion, (respuesta) => {
      if (!this.terminado) {
        this.dispatchEvent(new MessageEvent("message", { data: respuesta }));
      }
    });
  }

  terminate() {
    this.terminado = true;
  }
}

function usarWorkerFalso(modo: typeof WorkerFalso.modo = "normal") {
  WorkerFalso.modo = modo;
  vi.stubGlobal("Worker", WorkerFalso);
}

describe("unir", () => {
  it("une 2 PDF con todas sus páginas y en orden", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConPaginas([200, 300])],
      {},
    );
    expect(await anchosDe(resultado.datos)).toEqual([100, 200, 300]);
    expect(resultado.nombre).toBe("unido.pdf");
    expect(resultado.datos.type).toBe("application/pdf");
  });

  it("une 3 PDF respetando el orden recibido", async () => {
    const a = await pdfConPaginas([110, 120]);
    const b = await pdfConPaginas([210]);
    const c = await pdfConPaginas([310, 320, 330]);

    const directo = await ejecutarHerramienta(unir, [a, b, c], {});
    expect(await anchosDe(directo.datos)).toEqual([
      110, 120, 210, 310, 320, 330,
    ]);

    const alReves = await ejecutarHerramienta(unir, [c, b, a], {});
    expect(await anchosDe(alReves.datos)).toEqual([
      310, 320, 330, 210, 110, 120,
    ]);
  });

  it("acepta PDF con tabla xref clásica escritos a mano", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [crearPdfDePrueba(), crearPdfDePrueba()],
      {},
    );
    expect(await anchosDe(resultado.datos)).toEqual([595, 595]);
  });

  it("avisa del progreso de menos a más y termina en 1", async () => {
    const avisos: number[] = [];
    await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConPaginas([200])],
      {},
      { avisarProgreso: (fraccion) => avisos.push(fraccion) },
    );
    expect(avisos.length).toBeGreaterThan(1);
    expect(avisos).toEqual([...avisos].sort((x, y) => x - y));
    expect(avisos.at(-1)).toBe(1);
  });

  it("no pasa de las páginas máximas de la ficha, sumando todos los archivos", async () => {
    const mitad = Math.floor(unir.ficha.limites.paginasMaximas / 2) + 1;
    const grande = await pdfConPaginas(Array(mitad).fill(100));
    expect(
      await codigoDeError(ejecutarHerramienta(unir, [grande, grande], {})),
    ).toBe("demasiadas-paginas");
  });

  it("un PDF roto falla con pdf-danado y dice cuál es, sin quedarse colgado", async () => {
    const roto = new File(
      [new TextEncoder().encode("%PDF-1.7\nesto no es un PDF de verdad\n")],
      "roto.pdf",
      { type: "application/pdf" },
    );
    const error = await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), roto],
      {},
    ).catch((motivo: unknown) => motivo);
    expect(error).toBeInstanceOf(ErrorHerramienta);
    expect((error as ErrorHerramienta).codigo).toBe("pdf-danado");
    expect((error as ErrorHerramienta).archivo).toBe(1);
  });

  it("se cancela a medias si se aborta la señal", async () => {
    const controlador = new AbortController();
    const archivos = [
      await pdfConPaginas([100]),
      await pdfConPaginas([200]),
      await pdfConPaginas([300]),
    ];
    expect(
      await codigoDeError(
        ejecutarHerramienta(
          unir,
          archivos,
          {},
          {
            senal: controlador.signal,
            // Se aborta tras el primer archivo, antes de que acabe.
            avisarProgreso: () => controlador.abort(),
          },
        ),
      ),
    ).toBe("cancelado");
  });
});

/**
 * PDF con todo lo que no debe pasar al resultado. Cada dato lleva «SECRETO»
 * para poder buscarlo luego en cualquier objeto del resultado.
 */
async function pdfConDatosPrivados(): Promise<File> {
  const documento = await PDFDocument.create();
  documento.setTitle("TITULO-SECRETO");
  documento.setAuthor("AUTOR-SECRETO");
  const { context } = documento;
  const xmp = (texto: string) =>
    context.register(
      context.stream(`<x:xmpmeta>${texto}</x:xmpmeta>`, {
        Type: "Metadata",
        Subtype: "XML",
      }),
    );
  documento.catalog.set(PDFName.of("Metadata"), xmp("XMP-DOCUMENTO-SECRETO"));

  const pagina = documento.addPage([300, 400]);
  const nodo = pagina.node;
  nodo.set(PDFName.of("Metadata"), xmp("XMP-PAGINA-SECRETO"));
  const privado = context.obj({});
  privado.set(PDFName.of("Private"), PDFString.of("PIECEINFO-SECRETO"));
  nodo.set(PDFName.of("PieceInfo"), context.obj({ Aplicacion: privado }));
  nodo.set(
    PDFName.of("Thumb"),
    context.register(context.stream("THUMB-SECRETO", {})),
  );
  const alAbrir = context.obj({ S: "JavaScript" });
  alAbrir.set(PDFName.of("JS"), PDFString.of("app.alert('AA-SECRETO')"));
  nodo.set(PDFName.of("AA"), context.obj({ O: alAbrir }));

  const conJavaScript = context.obj({ S: "JavaScript" });
  conJavaScript.set(PDFName.of("JS"), PDFString.of("JS-ANOTACION-SECRETO"));
  const enlaceJs = context.obj({
    Type: "Annot",
    Subtype: "Link",
    Rect: [0, 0, 10, 10],
  });
  enlaceJs.set(PDFName.of("A"), conJavaScript);
  const web = context.obj({ S: "URI" });
  web.set(PDFName.of("URI"), PDFString.of("https://example.org/"));
  const enlaceWeb = context.obj({
    Type: "Annot",
    Subtype: "Link",
    Rect: [20, 0, 30, 10],
  });
  enlaceWeb.set(PDFName.of("A"), web);
  nodo.set(
    PDFName.of("Annots"),
    context.obj([context.register(enlaceJs), context.register(enlaceWeb)]),
  );

  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], "privado.pdf", {
    type: "application/pdf",
  });
}

/** Todo el modelo de objetos del resultado como texto, streams descomprimidos incluidos. */
function textoDeTodosLosObjetos(documento: PDFDocument): string {
  return documento.context
    .enumerateIndirectObjects()
    .map(([, objeto]) => {
      if (objeto instanceof PDFRawStream) {
        const contenido = decodePDFRawStream(objeto).decode();
        return `${objeto.dict.toString()} ${String.fromCharCode(...contenido)}`;
      }
      return objeto.toString();
    })
    .join(" ");
}

describe("unir no arrastra datos privados de los originales", () => {
  it("quita Info, XMP de documento y de página, PieceInfo, miniatura, AA y JavaScript", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConDatosPrivados(), await pdfConPaginas([100])],
      {},
    );
    const salida = await PDFDocument.load(await resultado.datos.arrayBuffer(), {
      updateMetadata: false,
    });

    expect(salida.getTitle()).toBeUndefined();
    expect(salida.getAuthor()).toBeUndefined();
    expect(salida.catalog.get(PDFName.of("Metadata"))).toBeUndefined();
    for (const pagina of salida.getPages()) {
      for (const clave of ["Metadata", "PieceInfo", "AA", "Thumb"]) {
        expect(pagina.node.get(PDFName.of(clave)), clave).toBeUndefined();
      }
    }
    const todo = textoDeTodosLosObjetos(salida);
    expect(todo).not.toContain("SECRETO");
    expect(todo).not.toContain("/JavaScript");

    // El enlace normal sigue funcionando.
    const anotaciones = salida.getPage(0).node.lookup(PDFName.of("Annots"));
    expect(anotaciones).toBeInstanceOf(PDFArray);
    const acciones = (anotaciones as PDFArray)
      .asArray()
      .map((_, i) => (anotaciones as PDFArray).lookup(i))
      .filter((anotacion) => anotacion instanceof PDFDict)
      .map((anotacion) => anotacion.lookup(PDFName.of("A")))
      .filter((accion) => accion instanceof PDFDict)
      .map((accion) => accion.lookup(PDFName.of("S"))?.toString());
    expect(acciones).toEqual(["/URI"]);
  });
});

async function pdfConCampo(nombre: string, valor: string): Promise<File> {
  return pdfConCampos([[nombre, valor]]);
}

/** Un PDF de una página con un campo de texto por cada par nombre-valor. */
async function pdfConCampos(
  campos: readonly (readonly [string, string])[],
): Promise<File> {
  const documento = await PDFDocument.create();
  const pagina = documento.addPage([300, 400]);
  for (const [indice, [nombre, valor]] of campos.entries()) {
    const campo = documento.getForm().createTextField(nombre);
    campo.setText(valor);
    campo.addToPage(pagina, {
      x: 10,
      y: 10 + 30 * indice,
      width: 100,
      height: 20,
    });
  }
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], "formulario.pdf", {
    type: "application/pdf",
  });
}

/** Un PDF con un enlace cuya acción es del tipo dado (y, si se pide, otra detrás con `/Next`). */
async function pdfConAccion(tipo: string, detras?: string): Promise<File> {
  const documento = await PDFDocument.create();
  const { context } = documento;
  const pagina = documento.addPage([300, 400]);
  const accion = context.obj({ S: tipo });
  accion.set(PDFName.of("F"), PDFString.of("ACCION-SECRETO"));
  if (detras !== undefined) {
    accion.set(PDFName.of("Next"), context.obj({ S: detras }));
  }
  const enlace = context.obj({
    Type: "Annot",
    Subtype: "Link",
    Rect: [0, 0, 10, 10],
  });
  enlace.set(PDFName.of("A"), accion);
  pagina.node.set(
    PDFName.of("Annots"),
    context.obj([context.register(enlace)]),
  );
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], "accion.pdf", {
    type: "application/pdf",
  });
}

describe("unir quita las acciones que hacen algo fuera del PDF", () => {
  it.each([["Launch"], ["SubmitForm"], ["ImportData"]])(
    "quita la acción /%s de un enlace",
    async (tipo) => {
      const resultado = await ejecutarHerramienta(
        unir,
        [await pdfConAccion(tipo), await pdfConPaginas([100])],
        {},
      );
      const salida = await PDFDocument.load(
        await resultado.datos.arrayBuffer(),
      );
      const todo = textoDeTodosLosObjetos(salida);
      expect(todo).not.toContain(`/${tipo}`);
      expect(todo).not.toContain("ACCION-SECRETO");
    },
  );

  it("quita también la acción si una de las que la siguen (/Next) es de esas", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConAccion("GoTo", "Launch"), await pdfConPaginas([100])],
      {},
    );
    const salida = await PDFDocument.load(await resultado.datos.arrayBuffer());
    expect(textoDeTodosLosObjetos(salida)).not.toContain("/Launch");
  });

  it("deja las acciones que se quedan dentro del documento", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConAccion("GoTo"), await pdfConPaginas([100])],
      {},
    );
    const salida = await PDFDocument.load(await resultado.datos.arrayBuffer());
    expect(textoDeTodosLosObjetos(salida)).toContain("/GoTo");
  });
});

/** Un PDF de una página con un `/AcroForm` con un campo de firma, con valor o vacío. */
async function pdfConCampoDeFirma(conValor: boolean): Promise<File> {
  const documento = await PDFDocument.create();
  documento.addPage([300, 400]);
  const { context } = documento;
  const campo = context.obj({ FT: "Sig", T: PDFString.of("Firma") });
  if (conValor) {
    campo.set(PDFName.of("V"), context.register(context.obj({ Type: "Sig" })));
  }
  documento.catalog.set(
    PDFName.of("AcroForm"),
    context.obj({ Fields: [context.register(campo)], SigFlags: 1 }),
  );
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], "firmado.pdf", {
    type: "application/pdf",
  });
}

describe("firmas digitales al unir", () => {
  it("si un original tiene una firma, el resultado avisa de que ya no vale", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConCampoDeFirma(true)],
      {},
    );
    expect(resultado.aviso).toBe("firma-invalidada");
  });

  it("sin firmas, el resultado no lleva aviso", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConPaginas([200])],
      {},
    );
    expect(resultado.aviso).toBeUndefined();
  });

  it("un campo de firma vacío no cuenta como firma", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConCampoDeFirma(false), await pdfConPaginas([100])],
      {},
    );
    expect(resultado.aviso).toBeUndefined();
  });

  it("el aviso también llega desde el worker", async () => {
    usarWorkerFalso();
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConCampoDeFirma(true), await pdfConPaginas([100])],
      {},
    );
    expect(WorkerFalso.instancias).toHaveLength(1);
    expect(resultado.aviso).toBe("firma-invalidada");
  });
});

describe("formularios al unir", () => {
  it("conserva los campos de todos y renombra los que se llaman igual", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [
        await pdfConCampo("nombre", "primero"),
        await pdfConPaginas([100]),
        await pdfConCampo("nombre", "segundo"),
        await pdfConCampo("otro", "tercero"),
      ],
      {},
    );
    const formulario = (
      await PDFDocument.load(await resultado.datos.arrayBuffer())
    ).getForm();
    const valores = formulario
      .getFields()
      .map((campo) => [
        campo.getName(),
        formulario.getTextField(campo.getName()).getText(),
      ]);
    expect(valores).toEqual([
      ["nombre", "primero"],
      ["nombre_2", "segundo"],
      ["otro", "tercero"],
    ]);
  });

  it("el nombre renombrado no choca con otro campo del mismo archivo", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [
        await pdfConCampo("nombre", "primero"),
        await pdfConCampos([
          ["nombre", "segundo"],
          ["nombre_2", "tercero"],
        ]),
      ],
      {},
    );
    const formulario = (
      await PDFDocument.load(await resultado.datos.arrayBuffer())
    ).getForm();
    const nombres = formulario.getFields().map((campo) => campo.getName());
    expect(new Set(nombres).size).toBe(nombres.length);
    expect(
      nombres.map((nombre) => [
        nombre,
        formulario.getTextField(nombre).getText(),
      ]),
    ).toEqual([
      ["nombre", "primero"],
      ["nombre_3", "segundo"],
      ["nombre_2", "tercero"],
    ]);
  });

  it("sin formularios en los originales, el resultado no tiene /AcroForm", async () => {
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConPaginas([200])],
      {},
    );
    const salida = await PDFDocument.load(await resultado.datos.arrayBuffer());
    expect(salida.catalog.get(PDFName.of("AcroForm"))).toBeUndefined();
  });
});

describe("unir en un worker", () => {
  it("usa un worker de módulo, le pasa el trabajo y lo termina al acabar", async () => {
    usarWorkerFalso();
    const avisos: number[] = [];
    const resultado = await ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConPaginas([200])],
      {},
      { avisarProgreso: (fraccion) => avisos.push(fraccion) },
    );
    expect(await anchosDe(resultado.datos)).toEqual([100, 200]);
    expect(WorkerFalso.instancias).toHaveLength(1);
    const [worker] = WorkerFalso.instancias;
    expect(worker.opciones?.type).toBe("module");
    expect(worker.terminado).toBe(true);
    expect(avisos.at(-1)).toBe(1);
  });

  it("traduce el código de error que manda el worker", async () => {
    usarWorkerFalso();
    const mitad = Math.floor(unir.ficha.limites.paginasMaximas / 2) + 1;
    const grande = await pdfConPaginas(Array(mitad).fill(100));
    expect(
      await codigoDeError(ejecutarHerramienta(unir, [grande, grande], {})),
    ).toBe("demasiadas-paginas");
    expect(WorkerFalso.instancias[0].terminado).toBe(true);
  });

  it("si el worker no llega a cargar, da desconocido y no se queda colgado", async () => {
    usarWorkerFalso("falla");
    expect(
      await codigoDeError(
        ejecutarHerramienta(
          unir,
          [await pdfConPaginas([100]), await pdfConPaginas([200])],
          {},
        ),
      ),
    ).toBe("desconocido");
    expect(WorkerFalso.instancias[0].terminado).toBe(true);
  });

  it("si el worker muere después de empezar, da sin-memoria y se termina", async () => {
    usarWorkerFalso("muere");
    expect(
      await codigoDeError(
        ejecutarHerramienta(
          unir,
          [await pdfConPaginas([100]), await pdfConPaginas([200])],
          {},
        ),
      ),
    ).toBe("sin-memoria");
    expect(WorkerFalso.instancias[0].terminado).toBe(true);
  });

  it("cancelar termina el worker aunque no haya respondido", async () => {
    usarWorkerFalso("callado");
    const controlador = new AbortController();
    const promesa = ejecutarHerramienta(
      unir,
      [await pdfConPaginas([100]), await pdfConPaginas([200])],
      {},
      { senal: controlador.signal },
    );
    await vi.waitFor(() => expect(WorkerFalso.instancias).toHaveLength(1));
    controlador.abort();
    expect(await codigoDeError(promesa)).toBe("cancelado");
    expect(WorkerFalso.instancias[0].terminado).toBe(true);
  });
});
