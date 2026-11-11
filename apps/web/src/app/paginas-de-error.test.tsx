import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { textos } from "@/textos/es";
import ErrorGlobal from "./global-error";
import NoEncontrada from "./not-found";

describe("páginas de error", () => {
  it("el error global pinta su propio documento en español", () => {
    const html = renderToStaticMarkup(<ErrorGlobal retry={() => {}} />);

    expect(html).toMatch(/^<html lang="es">/);
    expect(html).toContain("<body>");
    expect(html).toContain(textos.errorGlobal.titulo);
    expect(html).toContain(textos.errorGlobal.descripcion);
    expect(html).toContain(textos.errorGlobal.reintentar);
  });

  it("la página 404 está en español y enlaza con el inicio", () => {
    const html = renderToStaticMarkup(<NoEncontrada />);

    expect(html).toContain(textos.noEncontrada.titulo);
    expect(html).toContain(textos.noEncontrada.descripcion);
    expect(html).toMatch(
      new RegExp(`<a[^>]*href="/"[^>]*>${textos.noEncontrada.volver}</a>`),
    );
  });
});
