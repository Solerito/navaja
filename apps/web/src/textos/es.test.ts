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
    // Unir y el servidor rechazan cualquier cifrado, también el que solo pone restricciones y
    // se abre sin contraseña; el consejo no puede depender de «Imprimir», que puede estar
    // restringido.
    const restricciones = "con restricciones (de impresión, copia o edición)";
    const textosProtegido = [
      textos.errores["pdf-protegido"],
      textos.erroresDeArchivo["pdf-protegido"]("a.pdf"),
      textos.erroresDeArchivo["pdf-protegido"]("a.pdf", 2),
      textos.opciones.comprimir.antesDeSubir(300),
      textos.opciones.unir.antesDeUnir,
    ];
    for (const texto of textosProtegido) {
      expect(texto).toContain(restricciones);
      expect(texto).not.toContain("Imprimir");
    }
  });

  it("el error de archivo protegido (de unir) también cubre el cifrado con certificado", () => {
    // Unir da `pdf-protegido` con cualquier manejador de cifrado, también con
    // certificado (`/Adobe.PubSec`), que no lleva contraseña ni restricciones.
    expect(textos.erroresDeArchivo["pdf-protegido"]("a.pdf")).toContain(
      "o con certificado",
    );
  });

  it("unir ya no promete que los PDF con restricciones se unen", () => {
    expect(textos.herramientas.unir.descripcion).not.toMatch(/restricci/i);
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
