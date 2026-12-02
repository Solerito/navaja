// @vitest-environment happy-dom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { textos } from "@/textos/es";
import { blobZip, crearZip, JPEG, PNG } from "../pruebas/zip-de-prueba";
import { MAXIMO_CARACTERES_VISTA } from "./pintar";
import { VistaPrevia } from "./vista-previa";

/**
 * La vista previa en un DOM: lo que acaba en la página con un Markdown hostil,
 * las URL `blob:` que crea y suelta, y el botón de copiar con un documento
 * recortado.
 */

const CARPETA = "imagenes-abc123";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const HOSTIL = [
  "# Informe <img src=x onerror=alert(1)>",
  "",
  "<script>alert(1)</script> <br onload=alert(1)> <BR> <sup/> <mark class=x>m</mark>",
  "",
  "<u>abierta <svg onload=alert(1)>",
  "",
  `![](https://ejemplo.invalid/x.png) ![](data:image/png;base64,AAAA) ![[${CARPETA}/imagen-009.png]]`,
  "",
  `![[${CARPETA}/imagen-001.png|100]] ![[${CARPETA}/imagen-001.png]] ![](${CARPETA}/imagen-002.jpg)`,
  "",
  "[a](javascript:alert(1)) [b](&#106;avascript:alert(1)) <vbscript:x> [c](file:///etc/passwd)",
  "",
  "[d][r] https://ejemplo.invalid/ok",
  "",
  "[r]: data:text/html,x",
  "",
  "```mermaid",
  "graph TD; A-->B; <img src=x onerror=alert(1)>",
  "```",
  "",
].join("\n");

const ETIQUETAS = new Set([
  "P",
  "H1",
  "STRONG",
  "EM",
  "CODE",
  "PRE",
  "A",
  "IMG",
  "BR",
  "SUP",
  "U",
  "MARK",
]);

function zona(): HTMLElement {
  const elemento = document.querySelector<HTMLElement>(".vista-markdown");
  if (elemento === null) {
    throw new Error("Sin vista");
  }
  return elemento;
}

describe("VistaPrevia con un Markdown hostil", () => {
  it("en el DOM solo quedan etiquetas permitidas, imágenes blob: y enlaces http", async () => {
    const zip = await crearZip([
      { nombre: `${CARPETA}/imagen-001.png`, datos: PNG },
      { nombre: `${CARPETA}/imagen-002.jpg`, datos: JPEG },
      { nombre: "documento.md", datos: HOSTIL, metodo: 8 },
    ]);
    render(
      <VistaPrevia
        resultado={{ nombre: "documento.zip", datos: blobZip(zip) }}
      />,
    );
    await screen.findByRole("button", { name: textos.vistaMarkdown.copiar });
    const vista = zona();
    for (const elemento of vista.querySelectorAll("*")) {
      expect(ETIQUETAS.has(elemento.tagName), elemento.tagName).toBe(true);
      for (const atributo of elemento.getAttributeNames()) {
        expect(atributo).not.toMatch(/^on|^style$|^class$|^srcset$/i);
      }
    }
    const imagenes = [...vista.querySelectorAll("img")];
    expect(imagenes).toHaveLength(2);
    for (const imagen of imagenes) {
      expect(imagen.getAttribute("src")).toMatch(/^blob:/);
    }
    const enlaces = [...vista.querySelectorAll("a")];
    expect(enlaces).toHaveLength(1);
    expect(enlaces[0].getAttribute("href")).toBe("https://ejemplo.invalid/ok");
    expect(enlaces[0].getAttribute("rel")).toBe("noopener noreferrer nofollow");
    expect(vista.querySelector("pre code")?.textContent).toContain(
      "<img src=x onerror=alert(1)>",
    );
  });
});

describe("VistaPrevia: URL blob:", () => {
  it("al cambiar de resultado suelta las URL del anterior y pinta el nuevo", async () => {
    const revocar = vi.spyOn(URL, "revokeObjectURL");
    const primero = await crearZip([
      { nombre: `${CARPETA}/imagen-001.png`, datos: PNG },
      {
        nombre: "documento.md",
        datos: `# Primero\n\n![[${CARPETA}/imagen-001.png]]\n`,
      },
    ]);
    const { rerender } = render(
      <VistaPrevia
        resultado={{ nombre: "documento.zip", datos: blobZip(primero) }}
      />,
    );
    await screen.findByRole("heading", { name: "Primero" });
    const src = zona().querySelector("img")?.getAttribute("src") ?? "";
    expect(src).toMatch(/^blob:/);
    rerender(
      <VistaPrevia
        resultado={{
          nombre: "documento.md",
          datos: new Blob(["# Segundo\n"], { type: "text/markdown" }),
        }}
      />,
    );
    await screen.findByRole("heading", { name: "Segundo" });
    expect(screen.queryByRole("heading", { name: "Primero" })).toBeNull();
    expect(revocar).toHaveBeenCalledWith(src);
  });

  it("cada URL que crea la suelta al desmontar", async () => {
    const crear = vi.spyOn(URL, "createObjectURL");
    const revocar = vi.spyOn(URL, "revokeObjectURL");
    const imagenes = Array.from({ length: 5 }, (_, i) => ({
      nombre: `${CARPETA}/imagen-00${i + 1}.png`,
      datos: PNG,
    }));
    const zip = await crearZip([
      ...imagenes,
      {
        nombre: "documento.md",
        datos: imagenes.map((imagen) => `![](${imagen.nombre})`).join("\n\n"),
      },
    ]);
    const { unmount } = render(
      <VistaPrevia
        resultado={{ nombre: "documento.zip", datos: blobZip(zip) }}
      />,
    );
    await screen.findByRole("button", { name: textos.vistaMarkdown.copiar });
    const creadas = crear.mock.results.map((r) => r.value as string);
    expect(creadas).toHaveLength(5);
    unmount();
    for (const url of creadas) {
      expect(revocar).toHaveBeenCalledWith(url);
    }
  });

  it("si se desmonta mientras lee, no deja URL sin soltar", async () => {
    const crear = vi.spyOn(URL, "createObjectURL");
    const revocar = vi.spyOn(URL, "revokeObjectURL");
    const zip = await crearZip([
      { nombre: `${CARPETA}/imagen-001.png`, datos: PNG },
      { nombre: "documento.md", datos: "# x\n", metodo: 8 },
    ]);
    const { unmount } = render(
      <VistaPrevia
        resultado={{ nombre: "documento.zip", datos: blobZip(zip) }}
      />,
    );
    unmount();
    // Deja que acabe la lectura que estaba en marcha.
    await new Promise((resolver) => setTimeout(resolver, 50));
    const creadas = crear.mock.results.map((r) => r.value as string);
    const revocadas = revocar.mock.calls.map(([url]) => url);
    for (const url of creadas) {
      expect(revocadas).toContain(url);
    }
  });
});

describe("VistaPrevia: documento recortado", () => {
  it("dice que está recortada y copia el documento entero", async () => {
    const usuario = userEvent.setup();
    const escribir = vi.fn(async (_texto: string) => undefined);
    vi.stubGlobal("navigator", {
      ...navigator,
      clipboard: { writeText: escribir },
    });
    const linea = `${"a".repeat(99)}\n`;
    const md = `${linea.repeat(MAXIMO_CARACTERES_VISTA / linea.length + 10)}FINAL\n`;
    render(
      <VistaPrevia
        resultado={{
          nombre: "documento.md",
          datos: new Blob([md], { type: "text/markdown" }),
        }}
      />,
    );
    const copiar = await screen.findByRole("button", {
      name: textos.vistaMarkdown.copiar,
    });
    expect(
      screen.getByText(
        textos.vistaMarkdown.recortada(
          new Intl.NumberFormat("es-ES").format(MAXIMO_CARACTERES_VISTA),
        ),
      ),
    ).toBeTruthy();
    expect(zona().textContent).not.toContain("FINAL");
    await usuario.click(copiar);
    await waitFor(() => expect(escribir).toHaveBeenCalledWith(md));
  });
});
