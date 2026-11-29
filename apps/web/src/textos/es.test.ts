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

  it("pdf-protegido dice que también se rechazan los PDF con restricciones", () => {
    // El servidor rechaza cualquier cifrado, también el que solo pone restricciones y se abre
    // sin contraseña; el consejo no puede depender de «Imprimir», que puede estar restringido.
    const restricciones = "con restricciones (de impresión, copia o edición)";
    expect(textos.errores["pdf-protegido"]).toContain(restricciones);
    expect(textos.opciones.comprimir.antesDeSubir(300)).toContain(
      restricciones,
    );
    expect(textos.errores["pdf-protegido"]).not.toContain("Imprimir");
    expect(textos.erroresDeArchivo["pdf-protegido"]("a.pdf")).not.toContain(
      "Imprimir",
    );
  });

  it("el error de archivo protegido no da por hecho que haya contraseña", () => {
    // Unir también da `pdf-protegido` con un cifrado sin contraseña que no sabe
    // leer: con certificado, o con filtros distintos para streams y cadenas.
    expect(textos.erroresDeArchivo["pdf-protegido"]("a.pdf")).toContain(
      "o de una forma que no se puede abrir aquí",
    );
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
