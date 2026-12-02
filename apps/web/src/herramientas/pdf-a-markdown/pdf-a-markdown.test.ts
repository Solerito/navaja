import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { textos } from "@/textos/es";
import { esDeNavegador } from "../contrato";
import { obtenerHerramienta } from "../registro";
import { pdfAMarkdown } from ".";
import { ENLACES, IMAGENES, opcionesPorDefecto } from "./opciones";

/** La herramienta debe decir lo mismo en la web y en el servidor. */
const HERRAMIENTA_PY = join(
  import.meta.dirname,
  "../../../../api/src/navaja_api/herramientas/pdf_a_markdown/herramienta.py",
);
const RAPIDO_PY = join(HERRAMIENTA_PY, "../rapido.py");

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

  it("las opciones son las del servidor: mismos literales y mismos valores por defecto", () => {
    const herramienta = readFileSync(HERRAMIENTA_PY, "utf8");
    const rapido = readFileSync(RAPIDO_PY, "utf8");
    const literales = (codigo: string, nombre: string) =>
      new RegExp(`^${nombre} = Literal\\[([^\\]]*)\\]`, "m")
        .exec(codigo)?.[1]
        .split(",")
        .map((valor) => valor.trim().replaceAll('"', ""));
    expect(literales(rapido, "Imagenes")).toEqual([...IMAGENES]);
    expect(literales(rapido, "Enlaces")).toEqual([...ENLACES]);
    expect(pdfAMarkdown.opcionesPorDefecto).toEqual(opcionesPorDefecto);
    expect(opcionesPorDefecto).toEqual({
      imagenes: "incluir",
      enlaces: "estandar",
    });
    expect(herramienta).toContain('enlaces: Enlaces = "estandar"');
    expect(herramienta).toContain('imagenes: Imagenes = "incluir"');
  });

  it("tiene opciones y vista previa", () => {
    expect(pdfAMarkdown.Opciones).toBeDefined();
    expect(pdfAMarkdown.VistaResultado).toBeDefined();
  });

  it("tiene nombre, descripción y texto para antes de subir en es.ts", () => {
    const { nombre, descripcion } = textos.herramientas["pdf-a-markdown"];
    expect(nombre).toBeTruthy();
    expect(descripcion).toBeTruthy();
    const antes = textos.opciones["pdf-a-markdown"].antesDeSubir(150);
    expect(antes).toContain("150 páginas");
    expect(antes).toContain("protegidos");
    // Lo que hace el código: no lee el texto de las imágenes.
    expect(antes).toContain("escaneado");
    expect(antes).toContain("no hace OCR");
    // Qué se descarga depende de la opción «Imágenes»: lo dice cada opción.
    expect(antes).not.toContain(".zip");
    const { incluir, omitir } =
      textos.opciones["pdf-a-markdown"].imagenes.valores;
    expect(incluir.descripcion).toContain(".zip");
    expect(omitir.descripcion).toContain(".md");
    expect(omitir.descripcion).not.toContain(".zip");
  });

  it("el aviso de imágenes omitidas tiene su texto", () => {
    expect(textos.avisos["imagenes-omitidas"]).toBeTruthy();
  });

  it("los textos de las páginas escaneadas dicen lo que hace el servidor", () => {
    // Sin OCR: no se lee el texto de las imágenes; ni modos ni promesas de otro.
    const aviso = textos.avisos["paginas-escaneadas"];
    expect(aviso).toContain("escaneadas");
    expect(aviso).toContain("no lee su texto");
    expect(aviso).toContain("no hace OCR");
    expect(aviso).toContain("Falta el texto");
    const error = textos.errores["pdf-escaneado"];
    expect(error).toContain("escaneado");
    expect(error).toContain("no lee el texto de las imágenes");
    expect(error).toContain("No hay nada que descargar");
    for (const texto of [aviso, error]) {
      expect(texto).not.toMatch(/Preciso|Rápido|modo/);
    }
  });
});
