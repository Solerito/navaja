/**
 * Qué código da la unión cuando algo falla por dentro: falta de memoria en
 * cualquier paso, o un archivo que pasa la lectura pero que pdf-lib no sabe
 * copiar. Los fallos se provocan sustituyendo métodos de pdf-lib.
 */
import { PDFDocument } from "@cantoo/pdf-lib";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  type CodigoError,
  ErrorHerramienta,
  ejecutarHerramienta,
} from "../contrato";
import { unir } from ".";
import { atenderPeticion, type RespuestaUnion } from "./protocolo";

afterEach(() => {
  vi.restoreAllMocks();
});

async function pdf(ancho: number): Promise<File> {
  const documento = await PDFDocument.create();
  documento.addPage([ancho, 500]);
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], `${ancho}.pdf`, {
    type: "application/pdf",
  });
}

async function falloDe(
  promesa: Promise<unknown>,
): Promise<{ codigo: CodigoError; archivo: number | undefined }> {
  const error = await promesa.then(
    () => undefined,
    (motivo: unknown) => motivo,
  );
  expect(error).toBeInstanceOf(ErrorHerramienta);
  const { codigo, archivo } = error as ErrorHerramienta;
  return { codigo, archivo };
}

async function unirTres(): Promise<ReturnType<typeof falloDe>> {
  return falloDe(
    ejecutarHerramienta(
      unir,
      [await pdf(100), await pdf(200), await pdf(300)],
      {},
    ),
  );
}

const SIN_MEMORIA = new RangeError("Array buffer allocation failed");

describe("sin memoria al unir", () => {
  it("al leer un archivo: sin-memoria, no pdf-danado", async () => {
    vi.spyOn(PDFDocument, "load").mockRejectedValueOnce(SIN_MEMORIA);
    expect(await unirTres()).toEqual({
      codigo: "sin-memoria",
      archivo: undefined,
    });
  });

  it("al copiar las páginas: sin-memoria", async () => {
    const copiar = PDFDocument.prototype.copyPages;
    let llamadas = 0;
    vi.spyOn(PDFDocument.prototype, "copyPages").mockImplementation(function (
      this: PDFDocument,
      ...argumentos
    ) {
      llamadas += 1;
      return llamadas === 2
        ? Promise.reject(SIN_MEMORIA)
        : copiar.apply(this, argumentos);
    });
    expect(await unirTres()).toEqual({
      codigo: "sin-memoria",
      archivo: undefined,
    });
  });

  it("al guardar el resultado: sin-memoria", async () => {
    // Los PDF de prueba también se crean con `save`: primero se crean.
    const archivos = [await pdf(100), await pdf(200)];
    vi.spyOn(PDFDocument.prototype, "save").mockRejectedValueOnce(
      new RangeError("Out of memory"),
    );
    expect(await falloDe(ejecutarHerramienta(unir, archivos, {}))).toEqual({
      codigo: "sin-memoria",
      archivo: undefined,
    });
  });
});

describe("otros fallos dentro de la unión", () => {
  it("demasiadas-paginas es del total: no señala ningún archivo", async () => {
    const limite = unir.ficha.limites.paginasMaximas;
    const documento = await PDFDocument.create();
    for (let pagina = 0; pagina < limite; pagina++) {
      documento.addPage([100, 100]);
    }
    const bytes = await documento.save();
    const lleno = new File([bytes as Uint8Array<ArrayBuffer>], "lleno.pdf", {
      type: "application/pdf",
    });
    expect(
      await falloDe(ejecutarHerramienta(unir, [lleno, await pdf(100)], {})),
    ).toEqual({ codigo: "demasiadas-paginas", archivo: undefined });
  });

  it("un archivo que se lee pero no se puede copiar: pdf-danado, con su posición", async () => {
    const copiar = PDFDocument.prototype.copyPages;
    let llamadas = 0;
    vi.spyOn(PDFDocument.prototype, "copyPages").mockImplementation(function (
      this: PDFDocument,
      ...argumentos
    ) {
      llamadas += 1;
      return llamadas === 3
        ? Promise.reject(new TypeError("Cannot read properties of undefined"))
        : copiar.apply(this, argumentos);
    });
    expect(await unirTres()).toEqual({ codigo: "pdf-danado", archivo: 2 });
  });

  it("un fallo al añadir las páginas ya copiadas: desconocido, sin culpar a ningún archivo", async () => {
    // Limpiar las páginas y rehacer los formularios trabaja con lo que pdf-lib
    // ya ha leído: si falla, es un fallo de Navaja, no un archivo dañado.
    // Los PDF de prueba también usan `addPage`: primero se crean.
    const archivos = [await pdf(100), await pdf(200), await pdf(300)];
    const anadir = PDFDocument.prototype.addPage;
    let llamadas = 0;
    vi.spyOn(PDFDocument.prototype, "addPage").mockImplementation(function (
      this: PDFDocument,
      ...argumentos
    ) {
      llamadas += 1;
      if (llamadas === 2) {
        throw new TypeError("Cannot read properties of undefined");
      }
      return anadir.apply(this, argumentos);
    });
    expect(await falloDe(ejecutarHerramienta(unir, archivos, {}))).toEqual({
      codigo: "desconocido",
      archivo: undefined,
    });
  });

  it("una pila demasiado honda al leer (archivo malicioso): pdf-danado, no sin-memoria", async () => {
    const leer = PDFDocument.load;
    let lecturas = 0;
    vi.spyOn(PDFDocument, "load").mockImplementation((datos, opciones) =>
      lecturas++ === 1
        ? Promise.reject(new RangeError("Maximum call stack size exceeded"))
        : leer(datos, opciones),
    );
    expect(await unirTres()).toEqual({ codigo: "pdf-danado", archivo: 1 });
  });

  it("un fallo al guardar que no es de memoria: desconocido", async () => {
    const archivos = [await pdf(100), await pdf(200)];
    vi.spyOn(PDFDocument.prototype, "save").mockRejectedValueOnce(
      new Error("fallo interno"),
    );
    expect(await falloDe(ejecutarHerramienta(unir, archivos, {}))).toEqual({
      codigo: "desconocido",
      archivo: undefined,
    });
  });

  it("el protocolo responde siempre una sola vez al final, también al fallar", async () => {
    vi.spyOn(PDFDocument, "load").mockRejectedValueOnce(SIN_MEMORIA);
    const respuestas: RespuestaUnion[] = [];
    await atenderPeticion(
      {
        entradas: [
          await (await pdf(100)).arrayBuffer(),
          await (await pdf(200)).arrayBuffer(),
        ],
        paginasMaximas: 500,
      },
      (respuesta) => respuestas.push(respuesta),
    );
    const finales = respuestas.filter(
      ({ tipo }) => tipo === "resultado" || tipo === "error",
    );
    expect(finales).toEqual([{ tipo: "error", codigo: "sin-memoria" }]);
    expect(respuestas[0]).toEqual({ tipo: "en-marcha" });
  });
});
