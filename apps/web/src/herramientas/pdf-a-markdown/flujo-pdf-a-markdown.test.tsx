// @vitest-environment happy-dom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FlujoHerramienta } from "@/componentes/flujo-herramienta";
import { textos } from "@/textos/es";
import { crearPdfDePrueba } from "../pruebas/pdf-de-prueba";
import { crearZip, PNG } from "../pruebas/zip-de-prueba";

/**
 * La página de PDF a Markdown: las opciones, lo que viaja al servidor y la
 * vista previa con el botón de copiar. `fetch` simulado; el cliente de la API
 * es el de verdad.
 */

const ID = `${"m".repeat(40)}_-2`;
const URL_TRABAJO = `/api/trabajos/${ID}`;
const textosOpciones = textos.opciones["pdf-a-markdown"];
const MD =
  "# Informe\n\nTexto <script>x</script>\n\n![[imagenes-abc123/imagen-001.png]]\n";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

/** Crea el trabajo, lo da por terminado y sirve `datos` como resultado. */
function servidorFalso(
  datos: Uint8Array | string,
  tipo: string,
  nombre: string,
  aviso: string | null = null,
) {
  const falso = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      return json({ id: ID, estado: "en-cola", donde: "servidor" }, 202);
    }
    if (url === `${URL_TRABAJO}/resultado`) {
      return new Response(datos as BodyInit, {
        headers: {
          "Content-Type": tipo,
          "Content-Disposition": `attachment; filename="${nombre}"`,
        },
      });
    }
    return json({
      estado: "terminado",
      donde: "servidor",
      progreso: null,
      codigo: null,
      aviso,
    });
  });
  vi.stubGlobal("fetch", falso);
  return falso;
}

/** Crea el trabajo y lo da por fallado con ese código. */
function servidorQueFalla(codigo: string) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? json({ id: ID, estado: "en-cola", donde: "servidor" }, 202)
        : json({ estado: "error", donde: "servidor", codigo }),
    ),
  );
}

async function subirYProcesar(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.upload(
    screen.getByLabelText(/^Elige/) as HTMLInputElement,
    crearPdfDePrueba({ nombre: "informe.pdf", tamano: 2048 }),
  );
  await screen.findByText("informe.pdf");
  await usuario.click(
    screen.getByRole("button", { name: textos.flujo.procesar }),
  );
}

function radio(nombre: string): HTMLInputElement {
  return screen.getByRole("radio", { name: nombre }) as HTMLInputElement;
}

describe("página de pdf-a-markdown: opciones", () => {
  it("antes de subir dice qué PDF no admite y qué se descarga", () => {
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    expect(screen.getByText(textosOpciones.antesDeSubir(150))).toBeTruthy();
  });

  it("por defecto, con imágenes y enlaces estándar", () => {
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    expect(
      screen.getByRole("group", { name: textosOpciones.imagenes.titulo }),
    ).toBeTruthy();
    expect(
      screen.getByRole("group", { name: textosOpciones.enlaces.titulo }),
    ).toBeTruthy();
    expect(radio(textosOpciones.imagenes.valores.incluir.nombre).checked).toBe(
      true,
    );
    expect(radio(textosOpciones.enlaces.valores.estandar.nombre).checked).toBe(
      true,
    );
  });

  it("sin imágenes, el grupo de enlaces se desactiva y dice por qué", async () => {
    const usuario = userEvent.setup();
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    const enlaces = screen.getByRole("group", {
      name: textosOpciones.enlaces.titulo,
    }) as HTMLFieldSetElement;
    expect(enlaces.disabled).toBe(false);
    await usuario.click(radio(textosOpciones.imagenes.valores.omitir.nombre));
    expect(enlaces.disabled).toBe(true);
    expect(screen.getByText(textosOpciones.enlaces.sinImagenes)).toBeTruthy();
    await usuario.click(radio(textosOpciones.imagenes.valores.incluir.nombre));
    expect(enlaces.disabled).toBe(false);
    expect(screen.queryByText(textosOpciones.enlaces.sinImagenes)).toBeNull();
  });

  it("manda al servidor las opciones elegidas", async () => {
    const usuario = userEvent.setup();
    const falso = servidorFalso("# Hola\n", "text/markdown", "documento.md");
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    await usuario.click(radio(textosOpciones.enlaces.valores.obsidian.nombre));
    await usuario.click(radio(textosOpciones.imagenes.valores.omitir.nombre));
    await subirYProcesar(usuario);
    await screen.findByRole("link", { name: textos.flujo.descargar });
    const [url, init] = falso.mock.calls[0];
    expect(url).toBe("/api/trabajos?herramienta=pdf-a-markdown");
    expect(
      JSON.parse(new Headers(init?.headers).get("X-Navaja-Opciones") ?? ""),
    ).toEqual({ imagenes: "omitir", enlaces: "obsidian" });
  });
});

describe("página de pdf-a-markdown: PDF escaneados", () => {
  it("si el PDF es un escaneado, dice que el modo Rápido no lee el texto de las imágenes y no ofrece descarga", async () => {
    const usuario = userEvent.setup();
    servidorQueFalla("pdf-escaneado");
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    await subirYProcesar(usuario);
    await screen.findByRole("heading", { name: textos.flujo.tituloError });
    expect(screen.getByRole("alert").textContent).toContain(
      textos.errores["pdf-escaneado"],
    );
    expect(
      screen.queryByRole("link", { name: textos.flujo.descargar }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: textos.vistaMarkdown.copiar }),
    ).toBeNull();
  });

  it("si solo lo son algunas páginas, ofrece el Markdown con el aviso", async () => {
    const usuario = userEvent.setup();
    servidorFalso(
      "# Informe\n",
      "text/markdown",
      "documento.md",
      "paginas-escaneadas",
    );
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    await subirYProcesar(usuario);
    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(screen.getByText(textos.avisos["paginas-escaneadas"])).toBeTruthy();
    expect(
      await screen.findByRole("button", { name: textos.vistaMarkdown.copiar }),
    ).toBeTruthy();
  });
});

describe("página de pdf-a-markdown: vista previa", () => {
  it("pinta el .zip con su imagen, copia el texto entero y suelta las URL al volver a empezar", async () => {
    const usuario = userEvent.setup();
    const escribir = vi.fn(async (_texto: string) => undefined);
    vi.stubGlobal("navigator", {
      ...navigator,
      clipboard: { writeText: escribir },
    });
    const revocar = vi.spyOn(URL, "revokeObjectURL");
    const zip = await crearZip([
      { nombre: "imagenes-abc123/imagen-001.png", datos: PNG },
      { nombre: "documento.md", datos: MD },
    ]);
    servidorFalso(zip, "application/zip", "documento.zip");
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    await subirYProcesar(usuario);

    const copiar = await screen.findByRole("button", {
      name: textos.vistaMarkdown.copiar,
    });
    expect(
      screen.getByRole("heading", { name: textos.vistaMarkdown.titulo }),
    ).toBeTruthy();
    expect(
      screen.getByText(textos.vistaMarkdown.sinImagenesAlCopiar),
    ).toBeTruthy();
    const imagen = document.querySelector(".vista-markdown img");
    const src = imagen?.getAttribute("src") ?? "";
    expect(src).toMatch(/^blob:/);
    expect(document.querySelector(".vista-markdown script")).toBeNull();
    expect(screen.getByRole("heading", { name: "Informe" })).toBeTruthy();
    // La caja con desplazamiento se alcanza con el teclado y tiene nombre.
    const caja = screen.getByRole("region", {
      name: textos.vistaMarkdown.contenido,
    });
    expect(caja.getAttribute("tabindex")).toBe("0");
    expect(caja.classList.contains("vista-markdown")).toBe(true);

    await usuario.click(copiar);
    expect(escribir).toHaveBeenCalledWith(MD);
    expect(await screen.findByText(textos.vistaMarkdown.copiado)).toBeTruthy();

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    expect(screen.queryByText(textos.vistaMarkdown.titulo)).toBeNull();
    await waitFor(() => expect(revocar).toHaveBeenCalledWith(src));
  });

  it("si el portapapeles falla, lo dice", async () => {
    const usuario = userEvent.setup();
    vi.stubGlobal("navigator", {
      ...navigator,
      clipboard: {
        writeText: async () => {
          throw new DOMException("No", "NotAllowedError");
        },
      },
    });
    servidorFalso("# Solo texto\n", "text/markdown", "documento.md");
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    await subirYProcesar(usuario);
    await usuario.click(
      await screen.findByRole("button", { name: textos.vistaMarkdown.copiar }),
    );
    expect(
      await screen.findByText(textos.vistaMarkdown.errorCopiar),
    ).toBeTruthy();
    // Sin imágenes, no avisa de que no van al copiar.
    expect(
      screen.queryByText(textos.vistaMarkdown.sinImagenesAlCopiar),
    ).toBeNull();
  });

  it("si el .zip no cuadra, dice que no se puede mostrar y deja la descarga", async () => {
    const usuario = userEvent.setup();
    const zip = await crearZip([{ nombre: "documento.md", datos: MD, crc: 1 }]);
    servidorFalso(zip, "application/zip", "documento.zip");
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    await subirYProcesar(usuario);
    expect(
      await screen.findByText(textos.vistaMarkdown.noDisponible),
    ).toBeTruthy();
    expect(
      screen.getByRole("link", { name: textos.flujo.descargar }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: textos.vistaMarkdown.copiar }),
    ).toBeNull();
  });
});
