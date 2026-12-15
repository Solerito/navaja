// @vitest-environment happy-dom
/**
 * Intentos de romper los errores de unir (tarea 08) en el flujo: dos errores
 * seguidos, volver a unir tras un error con otro orden, nombres raros en el
 * mensaje, posiciones imposibles, cancelar justo después de «en marcha» y el
 * aviso de memoria en sus límites exactos al añadir y quitar archivos.
 */
import { PDFDocument } from "@cantoo/pdf-lib";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Flujo } from "@/componentes/flujo-herramienta";
import { formatearTamano } from "@/lib/formato";
import { textos } from "@/textos/es";
import { unir } from ".";
import { generarMiniatura } from "./miniatura-pdf";
import type { RespuestaUnion } from "./protocolo";

// pdf.js necesita un lienzo de verdad: aquí se simula la miniatura.
vi.mock("./miniatura-pdf", () => ({ generarMiniatura: vi.fn() }));

beforeEach(() => {
  vi.mocked(generarMiniatura).mockResolvedValue(
    new Blob(["png"], { type: "image/png" }),
  );
  let numero = 0;
  vi.spyOn(URL, "createObjectURL").mockImplementation(
    () => `blob:prueba-${++numero}`,
  );
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "deviceMemory");
});

// --- Archivos de prueba --------------------------------------------------------

async function pdf(nombre: string, ancho = 100): Promise<File> {
  const documento = await PDFDocument.create();
  documento.addPage([ancho, 500]);
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

function roto(nombre: string): File {
  return new File(
    [new TextEncoder().encode("%PDF-1.7\nesto no es un PDF de verdad\n")],
    nombre,
    { type: "application/pdf" },
  );
}

async function conClave(nombre: string): Promise<File> {
  const documento = await PDFDocument.create();
  documento.addPage([150, 500]);
  documento.encrypt({
    ownerPassword: "propietario-de-prueba",
    userPassword: "usuario-de-prueba",
  });
  const bytes = await documento.save();
  return new File([bytes as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

/** Un PDF válido de exactamente `tamano` bytes: el relleno va detrás de `%%EOF`. */
async function pdfDeTamano(nombre: string, tamano: number): Promise<File> {
  const base = await pdf(nombre);
  expect(tamano).toBeGreaterThanOrEqual(base.size);
  const archivo = new File([base, new Uint8Array(tamano - base.size)], nombre, {
    type: "application/pdf",
  });
  expect(archivo.size).toBe(tamano);
  return archivo;
}

// --- Ayudas de pantalla ---------------------------------------------------------

function boton(nombre: string): HTMLButtonElement {
  return screen.getByRole("button", { name: nombre }) as HTMLButtonElement;
}

function campo(): HTMLInputElement {
  return screen.getByLabelText(/^Elige/) as HTMLInputElement;
}

async function empezar(archivos: File[]) {
  const usuario = userEvent.setup();
  render(<Flujo herramienta={unir} />);
  await subir(usuario, archivos);
  return usuario;
}

async function subir(
  usuario: ReturnType<typeof userEvent.setup>,
  archivos: File[],
) {
  await usuario.upload(campo(), archivos);
  await screen.findByRole("heading", { name: textos.orden.titulo });
}

/** El texto de la región de alerta, cuando ya hay un error en pantalla. */
async function alertaDeError(): Promise<string> {
  const titulo = await screen.findByRole("heading", {
    name: textos.flujo.tituloError,
  });
  const alerta = titulo.closest('[role="alert"]');
  expect(alerta).not.toBeNull();
  return alerta?.textContent ?? "";
}

function regionDeEstado(): string {
  return document.querySelector('p[role="status"]')?.textContent ?? "";
}

// --- Errores ---------------------------------------------------------------------

describe("errores seguidos y volver a intentarlo", () => {
  it("un segundo error sustituye al primero en la alerta, sin que se queden los dos", async () => {
    const usuario = await empezar([await pdf("a.pdf"), roto("roto.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));
    const primero = textos.erroresDeArchivo["pdf-danado"]("roto.pdf");
    expect(await alertaDeError()).toContain(primero);

    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    // Al volver a elegir, la alerta queda vacía.
    expect(screen.queryByText(primero)).toBeNull();
    await subir(usuario, [await pdf("b.pdf"), await conClave("clave.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));

    const segundo = textos.erroresDeArchivo["pdf-protegido"]("clave.pdf");
    const alerta = await alertaDeError();
    expect(alerta).toContain(segundo);
    expect(alerta).not.toContain(primero);
    expect(
      screen.getAllByRole("heading", { name: textos.flujo.tituloError }),
    ).toHaveLength(1);
  });

  it("el mismo error dos veces seguidas vuelve a aparecer como un aviso nuevo", async () => {
    const usuario = await empezar([await pdf("a.pdf"), roto("roto.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));
    const mensaje = textos.erroresDeArchivo["pdf-danado"]("roto.pdf");
    const primero = screen.getByText(mensaje);
    expect(await alertaDeError()).toContain(mensaje);

    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    await subir(usuario, [await pdf("a.pdf"), roto("roto.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));
    expect(await alertaDeError()).toContain(mensaje);
    // Es otro nodo: el lector de pantalla lo lee otra vez.
    expect(screen.getByText(mensaje)).not.toBe(primero);
  });

  it("tras un error, con los archivos en otro orden, el mensaje nombra al roto en su nueva posición", async () => {
    const usuario = await empezar([
      await pdf("a.pdf"),
      roto("roto.pdf"),
      await pdf("c.pdf"),
    ]);
    await usuario.click(boton(textos.flujo.procesar));
    expect(await alertaDeError()).toContain(
      textos.erroresDeArchivo["pdf-danado"]("roto.pdf"),
    );

    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    await subir(usuario, [
      roto("roto.pdf"),
      await pdf("a.pdf"),
      await pdf("c.pdf"),
    ]);
    // De la 1.ª a la 3.ª posición: la posición que da el motor es 2.
    await usuario.click(boton(textos.orden.bajar("roto.pdf", 1, 3)));
    await usuario.click(boton(textos.orden.bajar("roto.pdf", 2, 3)));
    await usuario.click(boton(textos.flujo.procesar));
    const alerta = await alertaDeError();
    expect(alerta).toContain(textos.erroresDeArchivo["pdf-danado"]("roto.pdf"));
    expect(alerta).not.toContain("«a.pdf»");
    expect(alerta).not.toContain("«c.pdf»");

    // Y sin el roto, se une.
    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    await subir(usuario, [await pdf("a.pdf"), await pdf("c.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));
    await screen.findByRole("heading", { name: textos.flujo.tituloResultado });
  });

  // Con dos archivos que se llaman igual, el mensaje añade la posición del
  // roto: si no, sería idéntico sea cual sea y no se sabría cuál quitar. Pasa
  // al unir capítulos descargados de sitios distintos con el mismo nombre.
  it("con dos archivos del mismo nombre, el mensaje deja saber cuál es el roto", async () => {
    const mensajes: string[] = [];
    for (const lista of [
      [roto("doc.pdf"), await pdf("doc.pdf")],
      [await pdf("doc.pdf"), roto("doc.pdf")],
    ]) {
      const usuario = await empezar(lista);
      await usuario.click(boton(textos.flujo.procesar));
      mensajes.push(await alertaDeError());
      cleanup();
    }
    expect(mensajes[0]).not.toBe(mensajes[1]);
    expect(mensajes[0]).toContain(
      textos.erroresDeArchivo["pdf-danado"]("doc.pdf", 1),
    );
    expect(mensajes[1]).toContain(
      textos.erroresDeArchivo["pdf-danado"]("doc.pdf", 2),
    );
  });
});

describe("nombres raros en el mensaje", () => {
  it.each([
    ["con comillas latinas y dobles", '«informe» "final".pdf'],
    ["con HTML", "<b>negrita</b><img src=x onerror=alert(1)>.pdf"],
    ["con tildes compuestas y emoji", "café ñandú 🙂.pdf"],
    ["con espacios al principio y al final", "  espacios  .pdf"],
    ["muy largo", `${"n".repeat(251)}.pdf`],
  ])("%s: sale tal cual, como texto", async (_caso, nombre) => {
    const usuario = await empezar([await pdf("a.pdf"), roto(nombre)]);
    await usuario.click(boton(textos.flujo.procesar));
    const alerta = await alertaDeError();
    expect(alerta).toContain(textos.erroresDeArchivo["pdf-danado"](nombre));
    // Nada del nombre se interpreta como HTML.
    const region = document.querySelector('[role="alert"]');
    expect(region?.querySelector("b, img")).toBeNull();
  });
});

// --- Con un worker controlado ------------------------------------------------------

/** Worker de mentira que deja decidir qué responde y cuándo. */
class WorkerManual extends EventTarget {
  static instancias: WorkerManual[] = [];
  terminado = false;

  constructor() {
    super();
    WorkerManual.instancias.push(this);
  }

  postMessage() {}

  responder(respuesta: RespuestaUnion) {
    if (!this.terminado) {
      this.dispatchEvent(new MessageEvent("message", { data: respuesta }));
    }
  }

  morir() {
    if (!this.terminado) {
      this.dispatchEvent(new Event("error", { cancelable: true }));
    }
  }

  terminate() {
    this.terminado = true;
  }
}

function usarWorkerManual() {
  WorkerManual.instancias = [];
  vi.stubGlobal("Worker", WorkerManual);
}

async function workerEnMarcha(): Promise<WorkerManual> {
  await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
  const [worker] = WorkerManual.instancias;
  worker.responder({ tipo: "en-marcha" });
  return worker;
}

describe("con el worker", () => {
  it.each([
    ["fuera de la lista", 7],
    ["negativa", -1],
  ])(
    "una posición %s da el mensaje general, sin nombre ni «undefined»",
    async (_caso, posicion) => {
      usarWorkerManual();
      const usuario = await empezar([await pdf("a.pdf"), await pdf("b.pdf")]);
      await usuario.click(boton(textos.flujo.procesar));
      (await workerEnMarcha()).responder({
        tipo: "error",
        codigo: "pdf-protegido",
        archivo: posicion,
      });
      const alerta = await alertaDeError();
      expect(alerta).toContain(textos.errores["pdf-protegido"]);
      expect(alerta).not.toContain("undefined");
    },
  );

  it("salir de la página justo después de «en marcha» termina el worker sin enseñar ningún error", async () => {
    usarWorkerManual();
    const usuario = await empezar([await pdf("a.pdf"), await pdf("b.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));
    const worker = await workerEnMarcha();
    cleanup();
    expect(worker.terminado).toBe(true);
    // Si después llegara su muerte, ya no hay nadie esperando.
    worker.morir();
  });

  it("en marcha y luego un error del motor: el error manda, no «sin memoria»", async () => {
    usarWorkerManual();
    const usuario = await empezar([await pdf("a.pdf"), roto("roto.pdf")]);
    await usuario.click(boton(textos.flujo.procesar));
    const worker = await workerEnMarcha();
    worker.responder({ tipo: "error", codigo: "pdf-danado", archivo: 1 });
    // El navegador ya lo ha terminado: un «error» tardío no cambia el mensaje.
    worker.morir();
    const alerta = await alertaDeError();
    expect(alerta).toContain(textos.erroresDeArchivo["pdf-danado"]("roto.pdf"));
    expect(alerta).not.toContain(textos.errores["sin-memoria"]);
  });
});

// --- Aviso de memoria en los límites --------------------------------------------------

const MB = 1024 * 1024;

function parrafoDeAviso(): HTMLElement | null {
  return screen.queryByText(/memoria de este dispositivo/, { selector: "p" });
}

describe("aviso de memoria en el límite exacto", () => {
  it("al añadir y quitar: nada con el total justo en el límite, aviso con un byte más, y se anuncia al cruzarlo", async () => {
    // 0,25 GB: se avisa por encima de 8 MB (8 388 608 bytes).
    Object.defineProperty(navigator, "deviceMemory", {
      configurable: true,
      value: 0.25,
    });
    const usuario = await empezar([
      await pdfDeTamano("a.pdf", 4 * MB),
      await pdfDeTamano("b.pdf", 4 * MB - 1000),
    ]);
    expect(parrafoDeAviso()).toBeNull();

    // Justo 8 MB: todavía no.
    await subir(usuario, [await pdfDeTamano("c.pdf", 1000)]);
    expect(parrafoDeAviso()).toBeNull();
    expect(regionDeEstado()).not.toContain("memoria");

    // Se quita c y entra uno de 1001 bytes: 8 MB + 1.
    await usuario.click(boton(textos.subida.quitar("c.pdf", 3, 3)));
    await subir(usuario, [await pdfDeTamano("d.pdf", 1001)]);
    const aviso = textos.subida.avisoMemoria(formatearTamano(8 * MB + 1), 3);
    expect(parrafoDeAviso()?.textContent).toBe(aviso);
    expect(regionDeEstado()).toContain(aviso);

    // Por debajo otra vez al quitar b.
    await usuario.click(boton(textos.subida.quitar("b.pdf", 2, 3)));
    expect(parrafoDeAviso()).toBeNull();

    // Al volver a cruzarlo, se anuncia de nuevo.
    await subir(usuario, [await pdfDeTamano("b.pdf", 4 * MB - 1000)]);
    expect(parrafoDeAviso()).not.toBeNull();
    expect(regionDeEstado()).toContain(
      textos.subida.avisoMemoria(formatearTamano(8 * MB + 1), 3),
    );
  });

  it("si ya se avisaba, añadir otro actualiza el total del aviso pero no lo vuelve a anunciar", async () => {
    Object.defineProperty(navigator, "deviceMemory", {
      configurable: true,
      value: 0.25,
    });
    const usuario = await empezar([
      await pdfDeTamano("a.pdf", 5 * MB),
      await pdfDeTamano("b.pdf", 5 * MB),
    ]);
    expect(parrafoDeAviso()).not.toBeNull();
    await subir(usuario, [await pdfDeTamano("c.pdf", 1 * MB)]);
    expect(parrafoDeAviso()?.textContent).toBe(
      textos.subida.avisoMemoria(formatearTamano(11 * MB), 3),
    );
    expect(regionDeEstado()).toBe(textos.subida.anadidos(1));
  });

  it("en una pantalla táctil sin dato de memoria avisa por encima de 96 MB", async () => {
    vi.stubGlobal("matchMedia", (consulta: string) => ({
      matches: consulta === "(pointer: coarse)",
    }));
    await empezar([
      await pdfDeTamano("a.pdf", 48 * MB),
      await pdfDeTamano("b.pdf", 48 * MB + 1),
    ]);
    expect(parrafoDeAviso()?.textContent).toBe(
      textos.subida.avisoMemoria(formatearTamano(96 * MB + 1), 2),
    );
  });

  it("tras un error y empezar de nuevo, el aviso no sigue en pantalla", async () => {
    Object.defineProperty(navigator, "deviceMemory", {
      configurable: true,
      value: 0.25,
    });
    const usuario = await empezar([
      await pdfDeTamano("a.pdf", 5 * MB),
      roto("roto.pdf"),
      await pdfDeTamano("b.pdf", 5 * MB),
    ]);
    expect(parrafoDeAviso()).not.toBeNull();
    await usuario.click(boton(textos.flujo.procesar));
    await alertaDeError();
    expect(parrafoDeAviso()).toBeNull();
    await usuario.click(boton(textos.flujo.empezarDeNuevo));
    expect(parrafoDeAviso()).toBeNull();
  });
});
