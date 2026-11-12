import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  etiquetaPrivacidad,
  textosDeHerramienta,
} from "@/herramientas/contrato";
import { herramientas } from "@/herramientas/registro";
import { textos } from "@/textos/es";
import PaginaHerramienta, {
  ensureStatic,
  generateMetadata,
  generateStaticParams,
} from "./page";

function conId(id: string) {
  return { params: Promise.resolve({ id }) };
}

describe("página de herramienta", () => {
  it("genera un parámetro por herramienta del registro", () => {
    expect(generateStaticParams()).toEqual(
      herramientas.map(({ ficha }) => ({ id: ficha.id })),
    );
  });

  it.each(herramientas.map(({ ficha }) => [ficha.id, ficha] as const))(
    "%s muestra su título, descripción, etiqueta y zona de subida",
    async (id, ficha) => {
      const html = renderToStaticMarkup(await PaginaHerramienta(conId(id)));
      const { nombre, descripcion } = textosDeHerramienta(id);

      expect(html).toMatch(new RegExp(`<h1[^>]*>${nombre}</h1>`));
      expect(html).toContain(descripcion);
      expect(html).toContain(etiquetaPrivacidad(ficha.donde));
      expect(html).toMatch(/<input[^>]*type="file"/);
      expect(html).toMatch(
        new RegExp(`<a[^>]*href="/"[^>]*>${textos.herramienta.volver}</a>`),
      );
    },
  );

  it("un id desconocido responde notFound()", async () => {
    await expect(PaginaHerramienta(conId("no-existe"))).rejects.toMatchObject({
      digest: "NEXT_HTTP_ERROR_FALLBACK;404",
    });
  });

  it("exige navegación estática, para que un id desconocido dé 404 a la primera", () => {
    expect(ensureStatic).toBe("navigation");
  });

  it("el título de la pestaña es el nombre de la herramienta (el diseño raíz añade el sitio)", async () => {
    const [primera] = herramientas;
    const metadatos = await generateMetadata(conId(primera.ficha.id));
    expect(metadatos.title).toBe(textosDeHerramienta(primera.ficha.id).nombre);
    expect(await generateMetadata(conId("no-existe"))).toEqual({});
  });
});
