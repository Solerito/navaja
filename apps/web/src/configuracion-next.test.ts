import { describe, expect, it } from "vitest";
import configuracion from "../next.config";

/**
 * La imagen de Docker depende de estas opciones: sin `standalone` no hay
 * `server.js`, y si la caché vuelve al disco cada URL inventada deja archivos
 * nuevos (en un disco de solo lectura, un aviso en el registro por cada una).
 */
describe("configuración de Next para la imagen", () => {
  it("genera el servidor autónomo", () => {
    expect(configuracion.output).toBe("standalone");
  });

  it("apaga el optimizador de imágenes (`/_next/image` da 404 sin registrar nada)", () => {
    expect(configuracion.images?.unoptimized).toBe(true);
  });

  it("guarda la caché de respuestas solo en memoria y con tope", () => {
    expect(configuracion.experimental?.isrFlushToDisk).toBe(false);
    expect(configuracion.cacheMaxMemorySize).toBeGreaterThan(0);
    expect(configuracion.cacheMaxMemorySize).toBeLessThanOrEqual(
      64 * 1024 * 1024,
    );
  });
});
