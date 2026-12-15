import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import { herramientas } from "@/herramientas/registro";
import { config, idPublicado, proxy, RUTA_NO_ENCONTRADA } from "./proxy";

describe("proxy: solo pasan los ids del registro", () => {
  it("deja pasar todas las herramientas del registro", () => {
    for (const { ficha } of herramientas) {
      expect(idPublicado(`/herramientas/${ficha.id}`)).toBe(true);
    }
  });

  it.each([
    "/herramientas",
    "/herramientas/",
    "/herramientas/no-existe",
    "/herramientas/unir/extra",
    "/herramientas/%ZZ",
    "/herramientas/%E0%A4",
    "/herramientas/UNIR",
    "/herramientas/%75nir",
    "/herramientas/unir%2F",
  ])("rechaza %s", (ruta) => {
    expect(idPublicado(ruta)).toBe(false);
  });

  it("reescribe lo desconocido a una ruta fija que no es de ninguna herramienta", () => {
    const respuesta = proxy(
      new NextRequest("http://localhost/herramientas/%ZZ"),
    );
    expect(respuesta.headers.get("x-middleware-rewrite")).toBe(
      `http://localhost${RUTA_NO_ENCONTRADA}`,
    );
    expect(idPublicado(`/herramientas${RUTA_NO_ENCONTRADA}`)).toBe(false);
  });

  it("deja seguir una herramienta sin reescribir", () => {
    const respuesta = proxy(
      new NextRequest("http://localhost/herramientas/unir"),
    );
    expect(respuesta.headers.get("x-middleware-rewrite")).toBeNull();
  });

  it("solo se ejecuta bajo /herramientas", () => {
    expect(config.matcher).toEqual(["/herramientas", "/herramientas/:path*"]);
  });
});
