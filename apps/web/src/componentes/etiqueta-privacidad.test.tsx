import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Donde } from "@/herramientas/contrato";
import { EtiquetaPrivacidad } from "./etiqueta-privacidad";

/** Copiados tal cual de `docs/arquitectura.md`, sección Privacidad. */
const TEXTOS_DEL_PLAN: Record<Donde, string> = {
  navegador: "Se procesa en tu navegador. El archivo no sale de tu equipo.",
  servidor:
    "Se procesa en nuestro servidor. El archivo y el resultado se borran al descargarlo, al cancelar o, como mucho, a los 15 minutos.",
  "servidor-ia": "Se envía a un servicio externo de IA.",
};

describe("etiqueta de privacidad", () => {
  it.each(Object.entries(TEXTOS_DEL_PLAN) as [Donde, string][])(
    "%s dice exactamente lo que promete el plan",
    (donde, texto) => {
      const html = renderToStaticMarkup(<EtiquetaPrivacidad donde={donde} />);
      expect(html).toContain(`<span>${texto}</span>`);
      expect(html).toContain(`data-donde="${donde}"`);
      // El icono es decorativo: el lector de pantalla solo lee el texto.
      expect(html).toContain('aria-hidden="true"');
    },
  );
});
