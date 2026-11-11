import { describe, expect, it } from "vitest";
import { textos } from "./es";

/** Devuelve todas las hojas de un árbol de textos con su ruta. */
function recogerHojas(nodo: unknown, ruta = "textos"): [string, unknown][] {
  if (typeof nodo === "object" && nodo !== null) {
    return Object.entries(nodo).flatMap(([clave, valor]) =>
      recogerHojas(valor, `${ruta}.${clave}`),
    );
  }
  return [[ruta, nodo]];
}

describe("textos en español", () => {
  it("el sitio se llama Navaja", () => {
    expect(textos.sitio.nombre).toBe("Navaja");
  });

  it("cada texto es una cadena o una función que la construye", () => {
    const hojas = recogerHojas(textos);
    expect(hojas.length).toBeGreaterThan(0);
    for (const [ruta, valor] of hojas) {
      expect(["string", "function"], ruta).toContain(typeof valor);
    }
  });

  it("no hay ninguna cadena vacía ni con espacios sobrantes", () => {
    const cadenas = recogerHojas(textos).filter(
      ([, valor]) => typeof valor === "string",
    );
    expect(cadenas.length).toBeGreaterThan(0);
    for (const [ruta, valor] of cadenas) {
      expect(valor, ruta).not.toBe("");
      expect(valor, ruta).toBe(String(valor).trim());
    }
  });
});
