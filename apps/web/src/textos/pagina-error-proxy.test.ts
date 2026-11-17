import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { textos } from "@/textos/es";

/**
 * La página de error que sirve Caddy (`infra/errores/error.html`) es HTML
 * estático fuera de la web, así que no puede leer `es.ts`. Esta prueba falla
 * si sus textos dejan de coincidir con los del error global o si carga algo.
 */

const RUTA = join(import.meta.dirname, "../../../../infra/errores/error.html");
const html = readFileSync(RUTA, "utf8");
/** El HTML sin comentarios: lo que el navegador interpreta. */
const sinComentarios = html.replace(/<!--[\s\S]*?-->/g, "");

describe("página de error del proxy", () => {
  it("está en español y dice lo mismo que el error global", () => {
    expect(sinComentarios).toContain('<html lang="es">');
    expect(sinComentarios).toContain(
      `<title>${textos.sitio.plantillaTitulo.replace("%s", textos.errorGlobal.titulo)}</title>`,
    );
    expect(sinComentarios).toContain(`<h1>${textos.errorGlobal.titulo}</h1>`);
    expect(sinComentarios).toContain(textos.errorGlobal.descripcion);
    expect(sinComentarios).toContain(
      `<a href="">${textos.errorGlobal.reintentar}</a>`,
    );
  });

  it("no carga nada: ni scripts, ni hojas de estilo, ni recursos externos", () => {
    expect(sinComentarios).not.toMatch(
      /<(?:script|link|img|iframe|object|embed|source|video|audio)\b/i,
    );
    expect(sinComentarios).not.toMatch(/url\(|@import/i);
    expect(sinComentarios).not.toMatch(/\b(?:src|srcset)\s*=/i);
    const enlaces = [...sinComentarios.matchAll(/\bhref\s*=\s*"([^"]*)"/gi)];
    expect(enlaces.map((m) => m[1]).filter((u) => u.includes("//"))).toEqual(
      [],
    );
  });
});
