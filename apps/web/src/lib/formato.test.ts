import { describe, expect, it } from "vitest";
import { formatearTamano } from "./formato";

/** Las unidades van unidas a la cifra con un espacio que no se parte. */
const ESPACIO = "\u00a0";

describe("formatearTamano", () => {
  it.each([
    [0, "0 B"],
    [512, "512 B"],
    [1023, "1023 B"],
    [1024, "1 KB"],
    [1536, "1,5 KB"],
    [50 * 1024 * 1024, "50 MB"],
    [1.25 * 1024 * 1024, "1,3 MB"],
    [3 * 1024 ** 3, "3 GB"],
  ])("%d bytes se escriben «%s»", (bytes, esperado) => {
    expect(formatearTamano(bytes)).toBe(esperado.replace(" ", ESPACIO));
  });

  it.each([Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY])(
    "%d se escribe como 0 B, nunca «NaN B»",
    (valor) => {
      expect(formatearTamano(valor)).toBe(`0${ESPACIO}B`);
    },
  );

  it("no deja «1024 KB» al redondear: sube de unidad", () => {
    expect(formatearTamano(1024 * 1024 - 1)).toBe(`1${ESPACIO}MB`);
  });
});
