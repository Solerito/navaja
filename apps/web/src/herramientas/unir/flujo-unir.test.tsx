// @vitest-environment happy-dom
/**
 * Unir de punta a punta en el flujo: se eligen PDF, se reordenan con la lista
 * propia y el PDF descargado sale en el orden que se ve en pantalla.
 */
import { PDFDocument } from "@cantoo/pdf-lib";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Flujo } from "@/componentes/flujo-herramienta";
import { textos } from "@/textos/es";
import { unir } from ".";
import { generarMiniatura } from "./miniatura-pdf";

// pdf.js necesita un lienzo de verdad: aquí se simula la miniatura.
vi.mock("./miniatura-pdf", () => ({ generarMiniatura: vi.fn() }));

/** Lo que se ha pasado a `URL.createObjectURL`: miniaturas y resultado. */
let blobs: Blob[] = [];

beforeEach(() => {
  blobs = [];
  vi.mocked(generarMiniatura).mockResolvedValue(
    new Blob(["png"], { type: "image/png" }),
  );
  vi.spyOn(URL, "createObjectURL").mockImplementation((objeto) => {
    blobs.push(objeto as Blob);
    return `blob:prueba-${blobs.length}`;
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

/** PDF de una página cuyo ancho hace de marca. */
async function pdf(nombre: string, ancho: number): Promise<File> {
  const documento = await PDFDocument.create();
  documento.addPage([ancho, 500]);
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

async function anchosDelResultado(): Promise<number[]> {
  const resultado = blobs.find(({ type }) => type === "application/pdf");
  expect(resultado).toBeDefined();
  const documento = await PDFDocument.load(
    await (resultado as Blob).arrayBuffer(),
  );
  return documento.getPages().map((pagina) => pagina.getWidth());
}

function boton(nombre: string): HTMLButtonElement {
  return screen.getByRole("button", { name: nombre }) as HTMLButtonElement;
}

async function elegir(archivos: File[]) {
  const usuario = userEvent.setup();
  render(<Flujo herramienta={unir} />);
  await usuario.upload(screen.getByLabelText(/^Elige/), archivos);
  await screen.findByRole("heading", { name: textos.orden.titulo });
  return usuario;
}

describe("unir en el flujo", () => {
  it("el PDF unido sigue el orden que se ve tras reordenar", async () => {
    const usuario = await elegir([
      await pdf("á b.pdf", 100),
      await pdf("b.pdf", 200),
      await pdf("c.pdf", 300),
    ]);
    await usuario.click(boton(textos.orden.bajar("á b.pdf", 1, 3)));
    await usuario.click(boton(textos.orden.subir("c.pdf", 3, 3)));
    // En pantalla: b, c, á b.
    await usuario.click(boton(textos.flujo.procesar));

    await screen.findByRole("heading", { name: textos.flujo.tituloResultado });
    expect(await anchosDelResultado()).toEqual([200, 300, 100]);
    const descarga = screen.getByRole("link", { name: textos.flujo.descargar });
    expect(descarga.getAttribute("download")).toBe("unido.pdf");
  });

  it("quitar un archivo lo deja fuera del resultado", async () => {
    const usuario = await elegir([
      await pdf("a.pdf", 100),
      await pdf("b.pdf", 200),
      await pdf("c.pdf", 300),
    ]);
    await usuario.click(boton(textos.subida.quitar("b.pdf", 2, 3)));
    await usuario.click(boton(textos.flujo.procesar));
    await screen.findByRole("heading", { name: textos.flujo.tituloResultado });
    expect(await anchosDelResultado()).toEqual([100, 300]);
  });

  it("antes de unir dice que las firmas digitales dejan de valer", () => {
    render(<Flujo herramienta={unir} />);
    expect(screen.getByText(textos.opciones.unir.antesDeUnir)).toBeTruthy();
  });

  it("con un solo archivo no deja unir", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={unir} />);
    await usuario.upload(screen.getByLabelText(/^Elige/), [
      await pdf("solo.pdf", 100),
    ]);
    expect(boton(textos.flujo.procesar).disabled).toBe(true);
  });

  it("un PDF roto da el error, sin quedarse en «procesando», y se puede empezar de nuevo", async () => {
    const roto = new File(
      [new TextEncoder().encode("%PDF-1.7\nesto no es un PDF de verdad\n")],
      "roto.pdf",
      { type: "application/pdf" },
    );
    const usuario = await elegir([await pdf("a.pdf", 100), roto]);
    await usuario.click(boton(textos.flujo.procesar));

    const alerta = await screen.findByRole("heading", {
      name: textos.flujo.tituloError,
    });
    expect(
      within(alerta.parentElement as HTMLElement).getByText(
        textos.errores.desconocido,
      ),
    ).toBeTruthy();
    // El mensaje no repite el nombre del archivo.
    expect(alerta.parentElement?.textContent).not.toContain("roto.pdf");
    expect(screen.queryByText(textos.flujo.procesando)).toBeNull();
    expect(blobs.some(({ type }) => type === "application/pdf")).toBe(false);

    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    expect(screen.getByLabelText(/^Elige/)).toBeTruthy();
    expect(
      screen.queryByRole("heading", { name: textos.orden.titulo }),
    ).toBeNull();
  });
});
