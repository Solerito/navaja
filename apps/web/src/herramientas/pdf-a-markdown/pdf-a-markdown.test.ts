import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { textos } from "@/textos/es";
import { esDeNavegador } from "../contrato";
import { obtenerHerramienta } from "../registro";
import { pdfAMarkdown } from ".";

/** La herramienta debe decir lo mismo en la web y en el servidor. */
const HERRAMIENTA_PY = join(
  import.meta.dirname,
  "../../../../api/src/navaja_api/herramientas/pdf_a_markdown/herramienta.py",
);

describe("pdf-a-markdown en la web", () => {
  it("está en el registro y se ejecuta en el servidor", () => {
    expect(obtenerHerramienta("pdf-a-markdown")).toBe(pdfAMarkdown);
    expect(esDeNavegador(pdfAMarkdown)).toBe(false);
    expect(pdfAMarkdown.ficha.donde).toBe("servidor");
  });

  it("la ficha es la del servidor: un PDF, 50 MiB y las mismas páginas", () => {
    const codigo = readFileSync(HERRAMIENTA_PY, "utf8");
    const { entrada, limites } = pdfAMarkdown.ficha;
    expect(codigo).toContain('id="pdf-a-markdown"');
    expect(codigo).toContain('donde="servidor"');
    expect(entrada).toEqual({ minimoArchivos: 1, maximoArchivos: 1 });
    expect(codigo).toContain("minimo_archivos=1, maximo_archivos=1");
    expect(limites.tamanoMaximoBytes).toBe(50 * 1024 * 1024);
    expect(codigo).toContain("tamano_maximo_bytes=50 * 1024 * 1024");
    expect(codigo).toContain(`paginas_maximas=${limites.paginasMaximas}`);
  });

  it("no tiene opciones todavía: manda un objeto vacío", () => {
    expect(pdfAMarkdown.opcionesPorDefecto).toEqual({});
  });

  it("tiene nombre, descripción y texto para antes de subir en es.ts", () => {
    const { nombre, descripcion } = textos.herramientas["pdf-a-markdown"];
    expect(nombre).toBeTruthy();
    expect(descripcion).toBeTruthy();
    const antes = textos.opciones["pdf-a-markdown"].antesDeSubir(150);
    expect(antes).toContain("150 páginas");
    expect(antes).toContain("protegidos");
    expect(antes).toContain(".md");
    expect(antes).toContain(".zip");
  });

  it("el aviso de imágenes omitidas tiene su texto", () => {
    expect(textos.avisos["imagenes-omitidas"]).toBeTruthy();
  });
});
