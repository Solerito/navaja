import { describe, expect, it } from "vitest";
import { formatearTamano } from "./formato";

/** Espacio duro (U+00A0) entre la cifra y la unidad. */
const ESPACIO = " ";

function esperado(texto: string): string {
  return texto.replace(" ", ESPACIO);
}

describe("formatearTamano, bordes", () => {
  it.each([
    [1, "1 B"],
    [1075, "1 KB"],
    [1126, "1,1 KB"],
    [1024 * 1023, "1023 KB"],
    [1024 * 1024, "1 MB"],
    [50 * 1024 * 1024, "50 MB"],
    [50 * 1024 * 1024 + 1, "50 MB"],
    [1024 ** 3 - 1, "1 GB"],
    [1536 * 1024 ** 3, "1536 GB"],
    [12_345 * 1024 ** 3, "12.345 GB"],
  ])("%d bytes se escriben «%s»", (bytes, texto) => {
    expect(formatearTamano(bytes)).toBe(esperado(texto));
  });

  it("la cifra y la unidad no se separan al partir la línea", () => {
    expect(formatearTamano(2048)).toMatch(/^2 KB$/);
  });

  it("un número negativo se escribe como 0 B", () => {
    expect(formatearTamano(-5)).toBe(esperado("0 B"));
  });
});
