// @vitest-environment happy-dom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type {
  HerramientaNavegador,
  HerramientaServidor,
} from "@/herramientas/contrato";
import { herramientaDePrueba as ejemploNavegador } from "@/herramientas/pruebas/herramienta-de-prueba";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { formatearTamano } from "@/lib/formato";
import { textos } from "@/textos/es";
import { Flujo } from "./flujo-herramienta";

afterEach(cleanup);

const LIMITE = 1024;

/** La herramienta de ejemplo con otros límites, para no fabricar archivos de 50 MB. */
function conLimites(
  maximoArchivos: number,
  tamanoMaximoBytes = ejemploNavegador.ficha.limites.tamanoMaximoBytes,
): HerramientaNavegador<Record<string, never>> {
  return {
    ...ejemploNavegador,
    ficha: {
      ...ejemploNavegador.ficha,
      entrada: { minimoArchivos: 1, maximoArchivos },
      limites: { tamanoMaximoBytes, paginasMaximas: 300 },
    },
  };
}

function campoDeArchivos(): HTMLInputElement {
  return screen.getByLabelText(/^Elige/) as HTMLInputElement;
}

function zonaDeSoltar(): Element {
  const zona = campoDeArchivos().parentElement;
  if (zona === null) {
    throw new Error("El campo de archivos no está dentro de la zona.");
  }
  return zona;
}

function botonProcesar(): HTMLButtonElement {
  return screen.getByRole("button", {
    name: textos.flujo.procesar,
  }) as HTMLButtonElement;
}

function archivo(
  contenido: string | Uint8Array<ArrayBuffer>,
  nombre: string,
  tipo = "application/pdf",
): File {
  return new File([contenido], nombre, { type: tipo });
}

/** Un archivo cuya lectura falla, como uno borrado del disco tras elegirlo. */
function archivoIlegible(nombre: string): File {
  const roto = archivo("%PDF-1.4\n", nombre);
  Object.defineProperty(roto, "slice", {
    value: () => ({
      arrayBuffer: () =>
        Promise.reject(
          new DOMException("No se puede leer", "NotReadableError"),
        ),
    }),
  });
  return roto;
}

async function esperarRechazo(mensaje: string): Promise<void> {
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain(mensaje),
  );
}

describe("zona de subida: contenido del archivo", () => {
  it("rechaza un archivo vacío (0 bytes) como no PDF", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(campoDeArchivos(), archivo("", "vacio.pdf"));

    await esperarRechazo(textos.subida.rechazos.noEsPdf("vacio.pdf"));
    expect(screen.queryByText("vacio.pdf")).toBeNull();
    expect(botonProcesar().disabled).toBe(true);
  });

  it.each([
    ["la cabecera al final", "basura\n%%EOF\n%PDF-1.4"],
    ["un espacio delante", " %PDF-1.4\n%%EOF\n"],
    ["un BOM delante", "﻿%PDF-1.4\n%%EOF\n"],
    ["un salto de línea delante", "\n%PDF-1.4\n%%EOF\n"],
  ])("rechaza un archivo con %s", async (_caso, contenido) => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(campoDeArchivos(), archivo(contenido, "raro.pdf"));

    await esperarRechazo(textos.subida.rechazos.noEsPdf("raro.pdf"));
    expect(screen.queryByText("raro.pdf")).toBeNull();
  });

  it("acepta un PDF real aunque el tipo MIME y la extensión mientan", async () => {
    const usuario = userEvent.setup({ applyAccept: false });
    render(<Flujo herramienta={ejemploNavegador} />);
    const pdf = await crearPdfDePrueba().arrayBuffer();

    await usuario.upload(
      campoDeArchivos(),
      new File([pdf], "notas.txt", { type: "text/plain" }),
    );

    expect(await screen.findByText("notas.txt")).toBeTruthy();
    expect(botonProcesar().disabled).toBe(false);
  });

  it("rechaza un HTML que dice ser application/pdf", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(
      campoDeArchivos(),
      archivo("<!doctype html><title>x</title>", "pagina.pdf"),
    );

    await esperarRechazo(textos.subida.rechazos.noEsPdf("pagina.pdf"));
  });

  it("si no se puede leer el archivo, lo dice sin romper la página", async () => {
    render(<Flujo herramienta={conLimites(3)} />);

    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: { files: [archivoIlegible("borrado.pdf")] },
    });

    await esperarRechazo(textos.subida.rechazos.ilegible("borrado.pdf"));
    expect(campoDeArchivos()).toBeTruthy();
  });
});

describe("zona de subida: límite de tamaño", () => {
  it("acepta un PDF que pesa justo el máximo", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conLimites(1, LIMITE)} />);
    const pdf = crearPdfDePrueba({ nombre: "justo.pdf", tamano: LIMITE });
    expect(pdf.size).toBe(LIMITE);

    await usuario.upload(campoDeArchivos(), pdf);

    expect(await screen.findByText("justo.pdf")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("");
  });

  it("rechaza un PDF que pesa un byte más que el máximo", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conLimites(1, LIMITE)} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "pasado.pdf", tamano: LIMITE + 1 }),
    );

    await esperarRechazo(
      textos.subida.rechazos.demasiadoGrande(
        "pasado.pdf",
        formatearTamano(LIMITE),
      ),
    );
    expect(screen.queryByText("pasado.pdf")).toBeNull();
  });
});

describe("zona de subida: varios archivos", () => {
  it("de un lote mezclado añade los válidos y explica cada rechazo", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conLimites(3)} />);

    await usuario.upload(campoDeArchivos(), [
      crearPdfDePrueba({ nombre: "uno.pdf" }),
      archivo("MZ\u0090\u0000", "programa.pdf"),
      crearPdfDePrueba({ nombre: "dos.pdf" }),
      archivo("", "vacio.pdf"),
    ]);

    expect(await screen.findByText("uno.pdf")).toBeTruthy();
    expect(screen.getByText("dos.pdf")).toBeTruthy();
    const alerta = screen.getByRole("alert").textContent;
    expect(alerta).toContain(textos.subida.rechazos.noEsPdf("programa.pdf"));
    expect(alerta).toContain(textos.subida.rechazos.noEsPdf("vacio.pdf"));
    expect(screen.getByRole("status").textContent).toBe(
      textos.subida.anadidos(2),
    );
  });

  it("con un solo archivo permitido, de dos soltados se queda el primero y avisa", async () => {
    render(<Flujo herramienta={ejemploNavegador} />);

    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: {
        files: [
          crearPdfDePrueba({ nombre: "primero.pdf" }),
          crearPdfDePrueba({ nombre: "segundo.pdf" }),
        ],
      },
    });

    expect(await screen.findByText("primero.pdf")).toBeTruthy();
    expect(screen.queryByText("segundo.pdf")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain(
      textos.subida.rechazos.demasiados(1),
    );
  });

  it("el mismo archivo elegido dos veces aparece dos veces y se quita de uno en uno", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conLimites(3)} />);
    const pdf = crearPdfDePrueba({ nombre: "repetido.pdf" });

    await usuario.upload(campoDeArchivos(), pdf);
    await screen.findByText("repetido.pdf");
    await usuario.upload(campoDeArchivos(), pdf);

    await waitFor(() =>
      expect(screen.getAllByText("repetido.pdf")).toHaveLength(2),
    );
    const [primero] = screen.getAllByRole("button", {
      name: textos.subida.quitar("repetido.pdf", 1, 2),
    });
    await usuario.click(primero);
    expect(screen.getAllByText("repetido.pdf")).toHaveLength(1);
  });

  it("dos soltadas seguidas no pierden archivos", async () => {
    render(<Flujo herramienta={conLimites(3)} />);

    // La segunda llega antes de que termine de validarse la primera.
    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: { files: [crearPdfDePrueba({ nombre: "rapido-1.pdf" })] },
    });
    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: { files: [crearPdfDePrueba({ nombre: "rapido-2.pdf" })] },
    });

    await waitFor(() => expect(screen.getByText("rapido-2.pdf")).toBeTruthy());
    expect(screen.queryByText("rapido-1.pdf")).not.toBeNull();
  });
});

describe("zona de subida: nombres de archivo", () => {
  it("un nombre con HTML se muestra como texto y no se inyecta", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conLimites(3)} />);
    const nombreValido = '<img src=x onerror="alert(1)">.pdf';
    const nombreRechazado = "<script>alert(2)</script><b>negrita</b>.pdf";

    await usuario.upload(campoDeArchivos(), [
      crearPdfDePrueba({ nombre: nombreValido }),
      archivo("no soy un pdf", nombreRechazado),
    ]);

    expect(await screen.findByText(nombreValido)).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain(
      textos.subida.rechazos.noEsPdf(nombreRechazado),
    );
    expect(document.querySelector("img, script, b")).toBeNull();
  });

  it("un nombre larguísimo con tildes, emojis y espacios se muestra entero", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);
    const nombre = `${"Año fiscal – cuentas ñ 📄 ".repeat(40)}final.pdf`;

    await usuario.upload(campoDeArchivos(), crearPdfDePrueba({ nombre }));

    const fila = await screen.findByText(nombre);
    expect(fila.textContent).toBe(nombre);
    expect(
      screen.getByRole("button", { name: textos.subida.quitar(nombre, 1, 1) }),
    ).toBeTruthy();
  });
});

describe("zona de subida: acciones sin archivos", () => {
  it("soltar texto arrastrado (sin archivos) no hace nada", async () => {
    render(<Flujo herramienta={conLimites(3)} />);

    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: { files: [], types: ["text/plain"] },
    });

    // Da tiempo a que una validación asíncrona, si la hubiera, termine.
    await new Promise((resolver) => setTimeout(resolver, 20));
    expect(screen.getByRole("alert").textContent).toBe("");
    expect(screen.getByRole("status").textContent).toBe("");
    expect(screen.queryByText(textos.subida.tituloLista)).toBeNull();
  });

  it("cancelar el diálogo de archivos deja lo que ya estaba elegido", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "elegido.pdf" }),
    );
    await screen.findByText("elegido.pdf");

    // Al cancelar, el navegador deja el campo sin archivos.
    fireEvent.change(campoDeArchivos(), { target: { files: [] } });

    await new Promise((resolver) => setTimeout(resolver, 20));
    expect(screen.getByText("elegido.pdf")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("");
    expect(botonProcesar().disabled).toBe(false);
  });

  it("en una herramienta deshabilitada, soltar archivos no los añade", async () => {
    const deServidor: HerramientaServidor = {
      ficha: { ...ejemploNavegador.ficha, donde: "servidor" },
      opcionesPorDefecto: {},
    };
    render(<Flujo herramienta={deServidor} />);

    fireEvent.dragOver(zonaDeSoltar(), { dataTransfer: { dropEffect: "" } });
    expect(zonaDeSoltar().hasAttribute("data-encima")).toBe(false);
    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: { files: [crearPdfDePrueba({ nombre: "nada.pdf" })] },
    });

    await new Promise((resolver) => setTimeout(resolver, 20));
    expect(screen.queryByText("nada.pdf")).toBeNull();
  });

  it("marca la zona mientras se arrastra encima y la desmarca al soltar o salir", () => {
    render(<Flujo herramienta={conLimites(3)} />);
    const zona = zonaDeSoltar();

    fireEvent.dragEnter(zona, { dataTransfer: { dropEffect: "" } });
    expect(zona.hasAttribute("data-encima")).toBe(true);
    fireEvent.dragLeave(zona, { relatedTarget: document.body });
    expect(zona.hasAttribute("data-encima")).toBe(false);

    fireEvent.dragOver(zona, { dataTransfer: { dropEffect: "" } });
    expect(zona.hasAttribute("data-encima")).toBe(true);
    fireEvent.drop(zona, { dataTransfer: { files: [] } });
    expect(zona.hasAttribute("data-encima")).toBe(false);
  });
});

describe("zona de subida: accesibilidad", () => {
  it("el campo de archivo tiene etiqueta y lleva descritos los límites", () => {
    render(<Flujo herramienta={conLimites(3, LIMITE)} />);

    const campo = screen.getByLabelText(textos.subida.elegir(true), {
      exact: false,
    }) as HTMLInputElement;
    expect(campo.type).toBe("file");
    expect(campo.multiple).toBe(true);
    const idDescripcion = campo.getAttribute("aria-describedby") ?? "";
    expect(document.getElementById(idDescripcion)?.textContent).toBe(
      textos.subida.limites(
        1,
        3,
        formatearTamano(LIMITE),
        ejemploNavegador.ficha.limites.paginasMaximas,
      ),
    );
  });

  it("con un solo archivo permitido el campo no es múltiple", () => {
    render(<Flujo herramienta={ejemploNavegador} />);
    const campo = screen.getByLabelText(textos.subida.elegir(false), {
      exact: false,
    }) as HTMLInputElement;
    expect(campo.multiple).toBe(false);
  });

  it("las regiones de estado y de alerta existen antes de que pase nada", () => {
    render(<Flujo herramienta={ejemploNavegador} />);
    expect(screen.getByRole("status").getAttribute("aria-live")).toBe("polite");
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("cada botón «Quitar» tiene un nombre accesible distinto aunque los archivos se llamen igual", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conLimites(3)} />);

    await usuario.upload(campoDeArchivos(), [
      crearPdfDePrueba({ nombre: "factura.pdf" }),
      crearPdfDePrueba({ nombre: "factura.pdf" }),
      crearPdfDePrueba({ nombre: "otra.pdf" }),
    ]);
    await waitFor(() =>
      expect(screen.getAllByText("factura.pdf")).toHaveLength(2),
    );

    const nombres = screen
      .getAllByRole("button", { name: /^Quitar/ })
      .map((boton) => boton.getAttribute("aria-label"));
    expect(nombres).toHaveLength(3);
    expect(new Set(nombres).size).toBe(3);
  });
});
