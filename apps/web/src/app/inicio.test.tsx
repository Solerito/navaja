import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  etiquetaPrivacidad,
  textosDeHerramienta,
} from "@/herramientas/contrato";
import { herramientas } from "@/herramientas/registro";
import { textos } from "@/textos/es";
import Inicio from "./page";

describe("inicio", () => {
  const html = renderToStaticMarkup(<Inicio />);

  it("muestra el nombre y la descripción del sitio", () => {
    expect(html).toMatch(/<h1[^>]*>Navaja/);
    expect(html).toContain(textos.sitio.descripcion);
  });

  it("pinta una tarjeta por herramienta del registro", () => {
    expect(html.match(/<article\b/g)).toHaveLength(herramientas.length);
  });

  it.each(herramientas.map(({ ficha }) => [ficha.id, ficha] as const))(
    "la tarjeta de %s enlaza a su página y dice dónde se procesa",
    (id, ficha) => {
      const { nombre, descripcion } = textosDeHerramienta(id);
      expect(html).toMatch(
        new RegExp(`<a[^>]*href="/herramientas/${id}"[^>]*>${nombre}</a>`),
      );
      expect(html).toContain(descripcion);
      expect(html).toContain(etiquetaPrivacidad(ficha.donde));
    },
  );
});
