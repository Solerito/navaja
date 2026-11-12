import { describe, expect, it } from "vitest";
import { ejecutarHerramienta } from "../contrato";
import { crearPdfDePrueba } from "../pruebas/pdf-de-prueba";
import { ejemploNavegador } from ".";

describe("ejemplo-navegador", () => {
  it("devuelve exactamente los mismos bytes", async () => {
    const pdf = crearPdfDePrueba({ nombre: "informe.pdf", tamano: 2048 });
    const resultado = await ejecutarHerramienta(ejemploNavegador, [pdf], {});
    const originales = new Uint8Array(await pdf.arrayBuffer());
    const copiados = new Uint8Array(await resultado.datos.arrayBuffer());
    expect(copiados).toEqual(originales);
    expect(resultado.datos.type).toBe("application/pdf");
  });

  it("nombra la copia a partir del original", async () => {
    const resultado = await ejecutarHerramienta(
      ejemploNavegador,
      [crearPdfDePrueba({ nombre: "informe.pdf" })],
      {},
    );
    expect(resultado.nombre).toBe("informe-copia.pdf");
  });

  it.each([
    ["mi informe.v2.final.pdf", "mi informe.v2.final-copia.pdf"],
    ["Año fiscal ñ é.pdf", "Año fiscal ñ é-copia.pdf"],
    ["informe.PDF", "informe-copia.pdf"],
    ["informe", "informe-copia.pdf"],
    ["Factura 3.5", "Factura 3.5-copia.pdf"],
    ["informe.pdf.pdf", "informe.pdf-copia.pdf"],
    [".pdf", "copia.pdf"],
  ])("«%s» se descarga como «%s»", async (nombre, esperado) => {
    const resultado = await ejecutarHerramienta(
      ejemploNavegador,
      [crearPdfDePrueba({ nombre })],
      {},
    );
    expect(resultado.nombre).toBe(esperado);
  });

  it("avisa del progreso al terminar", async () => {
    const avisos: number[] = [];
    await ejecutarHerramienta(
      ejemploNavegador,
      [crearPdfDePrueba()],
      {},
      {
        avisarProgreso: (fraccion) => avisos.push(fraccion),
      },
    );
    expect(avisos.at(-1)).toBe(1);
  });

  it("funciona sin contexto", async () => {
    await expect(
      ejecutarHerramienta(ejemploNavegador, [crearPdfDePrueba()], {}),
    ).resolves.toBeDefined();
  });
});
