import {
  PDFDocument,
  PDFName,
  type PDFObject,
  type PDFRef,
  PDFString,
} from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";
import { MAXIMO_CAMPOS, tieneFirma } from "./firma";

/** Un diccionario indirecto con estas entradas. */
function objeto(
  documento: PDFDocument,
  entradas: Record<string, PDFObject>,
): PDFRef {
  const { context } = documento;
  const dict = context.obj({});
  for (const [clave, valor] of Object.entries(entradas)) {
    dict.set(PDFName.of(clave), valor);
  }
  return context.register(dict);
}

/** Documento de una página con un `/AcroForm` que tiene estas entradas. */
async function documentoConFormulario(
  entradas: (documento: PDFDocument) => Record<string, PDFObject>,
): Promise<PDFDocument> {
  const documento = await PDFDocument.create();
  documento.addPage([300, 400]);
  documento.catalog.set(
    PDFName.of("AcroForm"),
    objeto(documento, entradas(documento)),
  );
  return documento;
}

/** Un valor de firma (`/V`): un diccionario `/Sig`. */
const valorDeFirma = (documento: PDFDocument) =>
  objeto(documento, { Type: PDFName.of("Sig") });

describe("tieneFirma (mismo criterio que la API)", () => {
  it("sin formulario ni /Perms no hay firma", async () => {
    const documento = await PDFDocument.create();
    documento.addPage([300, 400]);
    expect(tieneFirma(documento)).toBe(false);
  });

  it.each(["DocMDP", "UR3"])(
    "un /Perms con /%s cuenta como firma",
    async (clave) => {
      const documento = await PDFDocument.create();
      documento.addPage([300, 400]);
      const permisos = documento.context.obj({});
      permisos.set(PDFName.of(clave), objeto(documento, {}));
      documento.catalog.set(PDFName.of("Perms"), permisos);
      expect(tieneFirma(documento)).toBe(true);
    },
  );

  it("el bit AppendOnly de SigFlags cuenta como firma; SignaturesExist solo, no", async () => {
    const conAppendOnly = await documentoConFormulario(({ context }) => ({
      SigFlags: context.obj(3),
      Fields: context.obj([]),
    }));
    const soloExisten = await documentoConFormulario(({ context }) => ({
      SigFlags: context.obj(1),
      Fields: context.obj([]),
    }));
    expect(tieneFirma(conAppendOnly)).toBe(true);
    expect(tieneFirma(soloExisten)).toBe(false);
  });

  it("un campo /Sig con /V es una firma; sin /V, no", async () => {
    const firmado = await documentoConFormulario((documento) => ({
      Fields: documento.context.obj([
        objeto(documento, {
          FT: PDFName.of("Sig"),
          V: valorDeFirma(documento),
        }),
      ]),
    }));
    const vacio = await documentoConFormulario((documento) => ({
      Fields: documento.context.obj([
        objeto(documento, { FT: PDFName.of("Sig") }),
      ]),
    }));
    expect(tieneFirma(firmado)).toBe(true);
    expect(tieneFirma(vacio)).toBe(false);
  });

  it("el tipo /Sig se hereda del campo padre", async () => {
    const documento = await documentoConFormulario((documento) => {
      const hijo = objeto(documento, {
        T: PDFString.of("hijo"),
        V: valorDeFirma(documento),
      });
      const padre = objeto(documento, {
        FT: PDFName.of("Sig"),
        Kids: documento.context.obj([hijo]),
      });
      return { Fields: documento.context.obj([padre]) };
    });
    expect(tieneFirma(documento)).toBe(true);
  });

  it("un campo de texto con valor no es una firma", async () => {
    const documento = await documentoConFormulario((documento) => ({
      Fields: documento.context.obj([
        objeto(documento, { FT: PDFName.of("Tx"), V: PDFString.of("hola") }),
      ]),
    }));
    expect(tieneFirma(documento)).toBe(false);
  });

  it("un ciclo en /Kids no lo cuelga", async () => {
    const documento = await documentoConFormulario(({ context }) => {
      const ref = context.nextRef();
      context.assign(ref, context.obj({ Kids: [ref] }));
      return { Fields: context.obj([ref]) };
    });
    expect(tieneFirma(documento)).toBe(false);
  });

  it("si el formulario pasa del tope de campos, se da por firmado", async () => {
    const documento = await documentoConFormulario((documento) => {
      const vacio = objeto(documento, {});
      return {
        Fields: documento.context.obj(
          Array.from({ length: MAXIMO_CAMPOS + 1 }, () => vacio),
        ),
      };
    });
    expect(tieneFirma(documento)).toBe(true);
  });
});
