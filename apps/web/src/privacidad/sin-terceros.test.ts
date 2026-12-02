import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * Promesa de privacidad: la web no carga nada de terceros.
 *
 * Se comprueba sobre lo que genera `npm run build` (carpeta `.next`), no
 * sobre el código fuente, porque es lo que recibe el navegador. Mira lo que
 * el navegador descarga solo (scripts, estilos, imágenes, fuentes, marcos);
 * un enlace `<a href>` a otro sitio no cuenta, porque no carga nada.
 */

const carpetaBuild = fileURLToPath(new URL("../../.next", import.meta.url));
/** `BUILD_ID` solo existe tras un build de producción (no con `next dev`). */
const hayBuild = existsSync(join(carpetaBuild, "BUILD_ID"));
/** En CI (variable `CI` definida) la falta de build es un fallo, no un salto. */
const enCI = Boolean(process.env.CI) && process.env.CI !== "false";

/** Empieza por `esquema://` o por `//`: apunta a otro servidor. */
const ES_EXTERNA = /^\s*(?:[a-z][a-z0-9+.-]*:)?\/\//i;

const ETIQUETAS_QUE_CARGAN =
  /<(?:script|link|img|iframe|source|video|audio|embed|object|track)\b[^>]*>/gi;
const ATRIBUTOS_CON_URL =
  /\b(src|href|srcset|imagesrcset|poster|data)\s*=\s*(?:"([^"]*)"|'([^']*)')/gi;
/** `<link>` que solo describen la página y no descargan nada. */
const LINK_QUE_NO_CARGA = /\brel\s*=\s*["'](?:canonical|alternate)["']/i;
const URL_DE_CSS = /url\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s]*))\s*\)/gi;
const IMPORT_DE_CSS = /@import\s+(?:"([^"]*)"|'([^']*)')/gi;

/** Archivos con alguna de las extensiones, sin entrar en cachés ni en `dev`. */
function listarArchivos(carpeta: string, extensiones: string[]): string[] {
  return readdirSync(carpeta, { withFileTypes: true }).flatMap((entrada) => {
    const ruta = join(carpeta, entrada.name);
    if (entrada.isDirectory()) {
      return entrada.name === "cache" || entrada.name === "dev"
        ? []
        : listarArchivos(ruta, extensiones);
    }
    return extensiones.some((ext) => entrada.name.endsWith(ext)) ? [ruta] : [];
  });
}

/** Direcciones que el CSS hace descargar: `url(...)` y `@import "..."`. */
function recursosDeCss(css: string): string[] {
  return [...css.matchAll(URL_DE_CSS), ...css.matchAll(IMPORT_DE_CSS)].map(
    (m) => m[1] ?? m[2] ?? m[3] ?? "",
  );
}

/** Direcciones que el HTML hace descargar, incluido el CSS que lleve dentro. */
function recursosDeHtml(html: string): string[] {
  const recursos: string[] = [];
  for (const [etiqueta] of html.matchAll(ETIQUETAS_QUE_CARGAN)) {
    if (/^<link\b/i.test(etiqueta) && LINK_QUE_NO_CARGA.test(etiqueta)) {
      continue;
    }
    for (const m of etiqueta.matchAll(ATRIBUTOS_CON_URL)) {
      const valor = m[2] ?? m[3] ?? "";
      if (m[1].toLowerCase().endsWith("srcset")) {
        // `srcset` trae varias direcciones: "a.png 1x, b.png 2x".
        recursos.push(...valor.split(",").map((c) => c.trim().split(/\s+/)[0]));
      } else {
        recursos.push(valor);
      }
    }
  }
  return [...recursos, ...recursosDeCss(html)];
}

describe("privacidad del build", () => {
  // Sin build no hay nada que mirar: en local la prueba se salta y Vitest lo
  // indica; en CI falla, para que no pase en verde sin haber comprobado nada.
  it.skipIf(!hayBuild && !enCI)(
    "el HTML y el CSS generados no cargan nada de otros dominios (necesita `npm run build`)",
    () => {
      expect(
        hayBuild,
        "No hay build: ejecuta `npm run build` antes de las pruebas (o `npm run verificar`)",
      ).toBe(true);

      const archivos = listarArchivos(carpetaBuild, [".html", ".css"]);
      expect(archivos.some((ruta) => ruta.endsWith(".html"))).toBe(true);
      expect(archivos.some((ruta) => ruta.endsWith(".css"))).toBe(true);

      const externas = archivos.flatMap((ruta) => {
        const contenido = readFileSync(ruta, "utf8");
        const recursos = ruta.endsWith(".css")
          ? recursosDeCss(contenido)
          : recursosDeHtml(contenido);
        return recursos
          .filter((recurso) => ES_EXTERNA.test(recurso))
          .map((recurso) => `${relative(carpetaBuild, ruta)}: ${recurso}`);
      });

      expect(externas).toEqual([]);
    },
  );

  // La CSP de Caddy (`img-src 'self' blob:`) no deja imágenes `data:`: el
  // HTML y el CSS de la web no pueden usarlas.
  it.skipIf(!hayBuild && !enCI)(
    "el HTML y el CSS generados no usan recursos data: (necesita `npm run build`)",
    () => {
      expect(hayBuild).toBe(true);
      const conData = listarArchivos(carpetaBuild, [".html", ".css"]).flatMap(
        (ruta) => {
          const contenido = readFileSync(ruta, "utf8");
          const recursos = ruta.endsWith(".css")
            ? recursosDeCss(contenido)
            : recursosDeHtml(contenido);
          return recursos
            .filter((recurso) => /^\s*data:/i.test(recurso))
            .map((recurso) => `${relative(carpetaBuild, ruta)}: ${recurso}`);
        },
      );
      expect(conData).toEqual([]);
    },
  );
});
