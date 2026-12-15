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
import { formatearTamano } from "@/lib/formato";
import { textos } from "@/textos/es";
import { unir } from ".";
import { generarMiniatura } from "./miniatura-pdf";

// pdf.js necesita un lienzo de verdad: aquí se simula la miniatura.
vi.mock("./miniatura-pdf", () => ({ generarMiniatura: vi.fn() }));

/** Lo que se ha pasado a `URL.createObjectURL`: miniaturas y resultado. */
let blobs: Blob[] = [];
/** Las URL `blob:` creadas y las liberadas. */
let creadas: string[] = [];
let liberadas: string[] = [];

beforeEach(() => {
  blobs = [];
  creadas = [];
  liberadas = [];
  vi.mocked(generarMiniatura).mockResolvedValue(
    new Blob(["png"], { type: "image/png" }),
  );
  vi.spyOn(URL, "createObjectURL").mockImplementation((objeto) => {
    blobs.push(objeto as Blob);
    const url = `blob:prueba-${blobs.length}`;
    creadas.push(url);
    return url;
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation((url) => {
    liberadas.push(url);
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  // `deviceMemory` solo existe si lo ha puesto una prueba.
  Reflect.deleteProperty(navigator, "deviceMemory");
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

  it("antes de unir dice qué PDF no admite y que las firmas dejan de valer", () => {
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

  it("un PDF roto dice cuál es y qué hacer, sin quedarse en «procesando», y se puede empezar de nuevo", async () => {
    const roto = new File(
      [new TextEncoder().encode("%PDF-1.7\nesto no es un PDF de verdad\n")],
      "roto.pdf",
      { type: "application/pdf" },
    );
    const usuario = await elegir([await pdf("a.pdf", 100), roto]);
    await usuario.click(boton(textos.flujo.procesar));

    const caja = await cajaDeError();
    expect(
      within(caja).getByText(textos.erroresDeArchivo["pdf-danado"]("roto.pdf")),
    ).toBeTruthy();
    expect(screen.queryByText(textos.flujo.procesando)).toBeNull();
    expect(blobs.some(({ type }) => type === "application/pdf")).toBe(false);
    sinUrlsSinLiberar();
    // El error ya lo lee la región de alerta: el foco va a la salida.
    expect(document.activeElement).toBe(boton(textos.flujo.empezarDeNuevo));

    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    expect(screen.getByLabelText(/^Elige/)).toBeTruthy();
    expect(
      screen.queryByRole("heading", { name: textos.orden.titulo }),
    ).toBeNull();
  });
});

/** La caja del error, dentro de la región de alerta que lee el lector de pantalla. */
async function cajaDeError(): Promise<HTMLElement> {
  const titulo = await screen.findByRole("heading", {
    name: textos.flujo.tituloError,
  });
  expect(titulo.closest('[role="alert"]')).not.toBeNull();
  return titulo.parentElement as HTMLElement;
}

/** Todas las URL `blob:` creadas (miniaturas incluidas) se han liberado. */
function sinUrlsSinLiberar() {
  expect(creadas.length).toBeGreaterThan(0);
  expect(new Set(liberadas)).toEqual(new Set(creadas));
}

/** PDF de una página cifrado con pdf-lib. */
async function pdfCifrado(
  nombre: string,
  contrasenas: { ownerPassword: string; userPassword?: string },
): Promise<File> {
  const documento = await PDFDocument.create();
  documento.addPage([150, 500]);
  documento.encrypt(contrasenas);
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

/** Worker que dice que ha empezado y muere sin responder, como sin memoria. */
class WorkerQueMuere extends EventTarget {
  static instancias: WorkerQueMuere[] = [];
  terminado = false;

  constructor() {
    super();
    WorkerQueMuere.instancias.push(this);
  }

  postMessage() {
    queueMicrotask(() => {
      this.dispatchEvent(
        new MessageEvent("message", { data: { tipo: "en-marcha" } }),
      );
      this.dispatchEvent(new Event("error", { cancelable: true }));
    });
  }

  terminate() {
    this.terminado = true;
  }
}

describe("errores claros al unir", () => {
  it("un PDF que pide contraseña dice cuál es y cómo quitársela", async () => {
    const usuario = await elegir([
      await pdf("a.pdf", 100),
      await pdfCifrado("con clave.pdf", {
        ownerPassword: "propietario-de-prueba",
        userPassword: "usuario-de-prueba",
      }),
    ]);
    await usuario.click(boton(textos.flujo.procesar));

    const caja = await cajaDeError();
    expect(
      within(caja).getByText(
        textos.erroresDeArchivo["pdf-protegido"]("con clave.pdf"),
      ),
    ).toBeTruthy();
    expect(blobs.some(({ type }) => type === "application/pdf")).toBe(false);
    sinUrlsSinLiberar();
  });

  it("un PDF con solo contraseña de propietario (restricciones) no se une: dice cuál es", async () => {
    const usuario = await elegir([
      await pdf("a.pdf", 100),
      await pdfCifrado("restringido.pdf", {
        ownerPassword: "propietario-de-prueba",
      }),
    ]);
    await usuario.click(boton(textos.flujo.procesar));

    const caja = await cajaDeError();
    expect(
      within(caja).getByText(
        textos.erroresDeArchivo["pdf-protegido"]("restringido.pdf"),
      ),
    ).toBeTruthy();
    expect(blobs.some(({ type }) => type === "application/pdf")).toBe(false);
    sinUrlsSinLiberar();
  });

  it("si el worker muere al unir, sugiere unir menos archivos o usar un ordenador", async () => {
    WorkerQueMuere.instancias = [];
    vi.stubGlobal("Worker", WorkerQueMuere);
    const usuario = await elegir([
      await pdf("a.pdf", 100),
      await pdf("b.pdf", 200),
    ]);
    await usuario.click(boton(textos.flujo.procesar));

    const caja = await cajaDeError();
    expect(within(caja).getByText(textos.errores["sin-memoria"])).toBeTruthy();
    expect(WorkerQueMuere.instancias[0].terminado).toBe(true);
    expect(screen.queryByText(textos.flujo.procesando)).toBeNull();
    sinUrlsSinLiberar();
  });

  it("si no hay memoria ni para leer los archivos, también da sin-memoria", async () => {
    const usuario = await elegir([
      await pdf("a.pdf", 100),
      await pdf("b.pdf", 200),
    ]);
    vi.spyOn(File.prototype, "arrayBuffer").mockRejectedValue(
      new RangeError("Array buffer allocation failed"),
    );
    await usuario.click(boton(textos.flujo.procesar));
    const caja = await cajaDeError();
    expect(within(caja).getByText(textos.errores["sin-memoria"])).toBeTruthy();
  });
});

/** Un PDF válido de `megas` MB: el relleno va detrás de `%%EOF`. */
async function pdfGrande(nombre: string, megas: number): Promise<File> {
  const base = await pdf(nombre, 100);
  return new File(
    [base, new Uint8Array(megas * 1024 * 1024 - base.size)],
    nombre,
    { type: "application/pdf" },
  );
}

function simularMemoria(gb: number) {
  Object.defineProperty(navigator, "deviceMemory", {
    configurable: true,
    value: gb,
  });
}

/** Lo que anuncia la región de estado del flujo (la lista tiene otras suyas). */
function regionDeEstado(): string {
  return document.querySelector('p[role="status"]')?.textContent ?? "";
}

/** El párrafo del aviso de memoria, si se ve. */
function parrafoDeAviso(): HTMLElement | null {
  return screen.queryByText(/memoria de este dispositivo/, { selector: "p" });
}

describe("aviso de memoria antes de unir", () => {
  it("con poca memoria avisa, lo anuncia y deja unir igualmente", async () => {
    // 0,25 GB: se avisa a partir de 8 MB.
    simularMemoria(0.25);
    const usuario = await elegir([
      await pdfGrande("a.pdf", 5),
      await pdfGrande("b.pdf", 5),
    ]);
    const aviso = textos.subida.avisoMemoria(
      formatearTamano(10 * 1024 * 1024),
      2,
    );
    expect(parrafoDeAviso()?.textContent).toBe(aviso);
    expect(regionDeEstado()).toContain(aviso);
    // Es un aviso, no un bloqueo.
    expect(boton(textos.flujo.procesar).disabled).toBe(false);

    // Con uno solo (5 MB) ya no hace falta.
    await usuario.click(boton(textos.subida.quitar("b.pdf", 2, 2)));
    expect(parrafoDeAviso()).toBeNull();
  });

  it("con un solo archivo, el aviso habla de ese archivo y no de «menos archivos»", async () => {
    simularMemoria(0.25);
    await elegir([await pdfGrande("a.pdf", 9)]);
    const aviso = textos.subida.avisoMemoria(
      formatearTamano(9 * 1024 * 1024),
      1,
    );
    expect(parrafoDeAviso()?.textContent).toBe(aviso);
    expect(aviso).not.toContain("menos archivos");
  });

  it("con memoria de sobra no avisa", async () => {
    simularMemoria(8);
    await elegir([await pdfGrande("a.pdf", 5), await pdfGrande("b.pdf", 5)]);
    expect(parrafoDeAviso()).toBeNull();
    expect(regionDeEstado()).not.toContain("memoria");
  });

  it("sin dato de memoria y sin pantalla táctil no avisa", async () => {
    await elegir([await pdfGrande("a.pdf", 5), await pdfGrande("b.pdf", 5)]);
    expect(parrafoDeAviso()).toBeNull();
  });
});
