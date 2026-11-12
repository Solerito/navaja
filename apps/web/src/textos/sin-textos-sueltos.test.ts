import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Revisión del código fuente: ningún componente escribe texto visible a mano.
 * Busca texto JSX literal y atributos que se leen en voz alta o se muestran.
 * Es una aproximación por patrones; no sustituye a revisar los cambios.
 */

const RAIZ = join(import.meta.dirname, "..");

function componentes(carpeta: string): string[] {
  return readdirSync(carpeta, { withFileTypes: true }).flatMap((entrada) => {
    const ruta = join(carpeta, entrada.name);
    if (entrada.isDirectory()) {
      return componentes(ruta);
    }
    return entrada.name.endsWith(".tsx") && !entrada.name.includes(".test.")
      ? [ruta]
      : [];
  });
}

function sinComentarios(codigo: string): string {
  return codigo
    .replace(/\{\s*\/\*[\s\S]*?\*\/\s*\}/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:"'`])\/\/.*$/gm, "$1");
}

/** Texto entre una etiqueta y su cierre, sin expresiones `{...}`. */
const TEXTO_JSX = />\s*([^<>{}\s][^<>{}]*?)\s*<\//g;
/** Atributos visibles o leídos por el lector de pantalla con una cadena fija. */
const ATRIBUTO_LITERAL =
  /\b(aria-label|aria-description|aria-valuetext|title|alt|placeholder)\s*=\s*["']([^"']+)["']/g;
const LETRA = /\p{L}/u;

const archivos = componentes(RAIZ);

describe("textos visibles", () => {
  it("hay componentes que revisar", () => {
    expect(archivos.length).toBeGreaterThan(0);
  });

  it.each(archivos.map((ruta) => [relative(RAIZ, ruta), ruta]))(
    "%s no escribe texto visible fuera de es.ts",
    (_nombre, ruta) => {
      const codigo = sinComentarios(readFileSync(ruta, "utf8"));
      const sueltos = [
        ...[...codigo.matchAll(TEXTO_JSX)].map((m) => m[1]),
        ...[...codigo.matchAll(ATRIBUTO_LITERAL)].map((m) => `${m[1]}=${m[2]}`),
      ].filter((texto) => LETRA.test(texto));
      expect(sueltos).toEqual([]);
    },
  );
});
