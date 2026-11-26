// @vitest-environment happy-dom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Activity } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  Contexto,
  HerramientaNavegador,
  HerramientaServidor,
  Resultado,
} from "@/herramientas/contrato";
import { herramientaDePrueba as ejemploNavegador } from "@/herramientas/pruebas/herramienta-de-prueba";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { Flujo, FlujoHerramienta } from "./flujo-herramienta";

// Sin `globals` en Vitest, Testing Library no limpia sola entre pruebas.
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

/** La herramienta de ejemplo, pero admitiendo hasta tres archivos. */
const deTres: HerramientaNavegador<Record<string, never>> = {
  ...ejemploNavegador,
  ficha: {
    ...ejemploNavegador.ficha,
    entrada: { minimoArchivos: 1, maximoArchivos: 3 },
  },
};

function campoDeArchivos(): HTMLInputElement {
  return screen.getByLabelText(/^Elige/) as HTMLInputElement;
}

/** La zona que recibe los archivos soltados es el contenedor del campo. */
function zonaDeSoltar(): Element {
  const zona = campoDeArchivos().parentElement;
  if (zona === null) {
    throw new Error("El campo de archivos no está dentro de la zona.");
  }
  return zona;
}

function ejecutableDisfrazado(nombre = "virus.pdf"): File {
  return new File([new Uint8Array([0x4d, 0x5a, 0x90, 0x00, 0x03])], nombre, {
    type: "application/pdf",
  });
}

describe("FlujoHerramienta", () => {
  it("busca la herramienta en el registro por su id", () => {
    render(<FlujoHerramienta id="unir" />);
    expect(screen.getByLabelText(/^Elige/)).toBeTruthy();
  });
});

describe("zona de subida y lista de archivos", () => {
  it("añade el archivo elegido con el selector y muestra su tamaño", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "informe.pdf", tamano: 2048 }),
    );

    expect(await screen.findByText("informe.pdf")).toBeTruthy();
    // Testing Library normaliza el espacio duro a uno normal al buscar.
    expect(screen.getByText("2 KB")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(
      textos.subida.anadidos(1),
    );
  });

  it("añade los archivos que se sueltan encima", async () => {
    render(<Flujo herramienta={deTres} />);

    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: {
        files: [
          crearPdfDePrueba({ nombre: "uno.pdf" }),
          crearPdfDePrueba({ nombre: "dos.pdf" }),
        ],
      },
    });

    expect(await screen.findByText("uno.pdf")).toBeTruthy();
    expect(screen.getByText("dos.pdf")).toBeTruthy();
  });

  it("rechaza un archivo que no es PDF y dice cuál", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(campoDeArchivos(), ejecutableDisfrazado());

    const alerta = await screen.findByRole("alert");
    await waitFor(() =>
      expect(alerta.textContent).toContain(
        textos.subida.rechazos.noEsPdf("virus.pdf"),
      ),
    );
    expect(screen.queryByText("virus.pdf")).toBeNull();
    expect(
      (
        screen.getByRole("button", {
          name: textos.flujo.procesar,
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });

  it("rechaza un PDF más grande que el máximo con el límite en el mensaje", async () => {
    const usuario = userEvent.setup();
    const pequena: HerramientaNavegador<Record<string, never>> = {
      ...ejemploNavegador,
      ficha: {
        ...ejemploNavegador.ficha,
        limites: { tamanoMaximoBytes: 1024, paginasMaximas: 300 },
      },
    };
    render(<Flujo herramienta={pequena} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "grande.pdf", tamano: 2048 }),
    );

    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toContain(
        textos.subida.rechazos.demasiadoGrande("grande.pdf", "1\u00a0KB"),
      ),
    );
  });

  it("con tope total, no añade el archivo que no cabe y dice cuál", async () => {
    const conTope: HerramientaNavegador<Record<string, never>> = {
      ...deTres,
      ficha: {
        ...deTres.ficha,
        limites: {
          ...deTres.ficha.limites,
          tamanoTotalMaximoBytes: 1500,
        },
      },
    };
    render(<Flujo herramienta={conTope} />);

    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: {
        files: [
          crearPdfDePrueba({ nombre: "uno.pdf", tamano: 800 }),
          crearPdfDePrueba({ nombre: "grande.pdf", tamano: 800 }),
          crearPdfDePrueba({ nombre: "pequeno.pdf", tamano: 500 }),
        ],
      },
    });

    expect(await screen.findByText("uno.pdf")).toBeTruthy();
    expect(screen.getByText("pequeno.pdf")).toBeTruthy();
    expect(screen.queryByText("grande.pdf")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain(
      textos.subida.rechazos.totalDemasiadoGrande("grande.pdf", "1,5\u00a0KB"),
    );
  });

  it("no pasa del máximo de archivos y avisa", async () => {
    render(<Flujo herramienta={deTres} />);

    fireEvent.drop(zonaDeSoltar(), {
      dataTransfer: {
        files: ["a", "b", "c", "d"].map((letra) =>
          crearPdfDePrueba({ nombre: `${letra}.pdf` }),
        ),
      },
    });

    expect(await screen.findByText("c.pdf")).toBeTruthy();
    expect(screen.queryByText("d.pdf")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain(
      textos.subida.rechazos.demasiados(3),
    );
  });

  it("con un solo archivo permitido, elegir otro sustituye al anterior", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "a.pdf" }),
    );
    await screen.findByText("a.pdf");
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "b.pdf" }),
    );

    expect(await screen.findByText("b.pdf")).toBeTruthy();
    expect(screen.queryByText("a.pdf")).toBeNull();
  });

  it("un archivo rechazado no quita el que ya estaba elegido", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "bueno.pdf" }),
    );
    await screen.findByText("bueno.pdf");
    await usuario.upload(campoDeArchivos(), ejecutableDisfrazado());

    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toContain(
        textos.subida.rechazos.noEsPdf("virus.pdf"),
      ),
    );
    expect(screen.getByText("bueno.pdf")).toBeTruthy();
  });

  it("quita un archivo de la lista", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={deTres} />);

    await usuario.upload(campoDeArchivos(), [
      crearPdfDePrueba({ nombre: "uno.pdf" }),
      crearPdfDePrueba({ nombre: "dos.pdf" }),
    ]);
    await screen.findByText("dos.pdf");

    await usuario.click(
      screen.getByRole("button", {
        name: textos.subida.quitar("uno.pdf", 1, 2),
      }),
    );

    expect(screen.queryByText("uno.pdf")).toBeNull();
    expect(screen.getByText("dos.pdf")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(
      textos.subida.quitado("uno.pdf"),
    );
  });
});

describe("flujo de una herramienta", () => {
  it("con la herramienta de ejemplo llega al resultado y ofrece descargarlo", async () => {
    const usuario = userEvent.setup();
    // El archivo no sale del equipo: nada de red en todo el flujo.
    if (typeof navigator.sendBeacon !== "function") {
      Object.defineProperty(navigator, "sendBeacon", {
        configurable: true,
        value: () => true,
        writable: true,
      });
    }
    const red = [
      vi.spyOn(globalThis, "fetch"),
      vi.spyOn(XMLHttpRequest.prototype, "open"),
      vi.spyOn(navigator, "sendBeacon"),
    ];
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "informe.pdf", tamano: 2048 }),
    );
    await screen.findByText("informe.pdf");
    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.procesar }),
    );

    const descarga = await screen.findByRole("link", {
      name: textos.flujo.descargar,
    });
    expect(descarga.getAttribute("download")).toBe("informe-copia.pdf");
    expect(descarga.getAttribute("href")).toMatch(/^blob:/);
    expect(screen.getByText("informe-copia.pdf")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(
      textos.flujo.resultadoListo,
    );
    // El foco va al resultado, porque el botón pulsado ya no está.
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: textos.flujo.tituloResultado }),
    );

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    expect(screen.queryByText("informe.pdf")).toBeNull();
    expect(document.activeElement).toBe(campoDeArchivos());
    for (const espia of red) {
      expect(espia).not.toHaveBeenCalled();
    }
  });

  it("si la herramienta falla, muestra el error y permite empezar de nuevo", async () => {
    const usuario = userEvent.setup();
    const rota: HerramientaNavegador<Record<string, never>> = {
      ...ejemploNavegador,
      ejecutar: () => Promise.reject(new Error("fallo interno")),
    };
    render(<Flujo herramienta={rota} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "informe.pdf" }),
    );
    await screen.findByText("informe.pdf");
    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.procesar }),
    );

    await screen.findByRole("heading", { name: textos.flujo.tituloError });
    expect(screen.getByRole("alert").textContent).toContain(
      textos.errores.desconocido,
    );
    // El detalle interno no llega a la interfaz.
    expect(screen.queryByText(/fallo interno/)).toBeNull();
    // La alerta ya lee el error; el foco va a la salida, no al título, para no leerlo dos veces.
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    expect(
      screen.queryByRole("heading", { name: textos.flujo.tituloError }),
    ).toBeNull();
    expect(campoDeArchivos()).toBeTruthy();
  });

  it("una herramienta de servidor queda deshabilitada y lo explica", () => {
    const deServidor: HerramientaServidor = {
      ficha: { ...ejemploNavegador.ficha, donde: "servidor" },
      opcionesPorDefecto: {},
    };
    render(<Flujo herramienta={deServidor} />);

    expect(screen.getByText(textos.herramienta.noDisponible)).toBeTruthy();
    expect(campoDeArchivos().disabled).toBe(true);
    expect(
      (
        screen.getByRole("button", {
          name: textos.flujo.procesar,
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });
});

/** Un PDF cuya cabecera no se puede leer hasta que la prueba lo suelte. */
function pdfLento(nombre: string) {
  const pdf = crearPdfDePrueba({ nombre });
  let soltar!: () => void;
  const libre = new Promise<void>((resolver) => {
    soltar = resolver;
  });
  const cortar = pdf.slice.bind(pdf);
  Object.defineProperty(pdf, "slice", {
    value: (...argumentos: Parameters<Blob["slice"]>) => {
      const trozo = cortar(...argumentos);
      return {
        arrayBuffer: async () => {
          await libre;
          return trozo.arrayBuffer();
        },
      } as Blob;
    },
  });
  return { pdf, soltar };
}

/** Una promesa que se resuelve desde fuera. */
function aplazada<T>() {
  let resolver!: (valor: T) => void;
  const promesa = new Promise<T>((r) => {
    resolver = r;
  });
  return { promesa, resolver };
}

function resultadoDePrueba(): Resultado {
  return {
    nombre: "salida.pdf",
    datos: new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
  };
}

type Ejecutar = HerramientaNavegador<Record<string, never>>["ejecutar"];

/** La herramienta de tres archivos, apuntando con qué archivos se ejecuta. */
function conRegistro(ejecutar: Ejecutar = deTres.ejecutar) {
  const llamadas: { nombres: string[]; contexto: Contexto }[] = [];
  const herramienta: HerramientaNavegador<Record<string, never>> = {
    ...deTres,
    ejecutar: (archivos, opciones, contexto) => {
      llamadas.push({ nombres: archivos.map((a) => a.name), contexto });
      return ejecutar(archivos, opciones, contexto);
    },
  };
  return { herramienta, llamadas };
}

function botonProcesar(): HTMLButtonElement {
  return screen.getByRole("button", {
    name: textos.flujo.procesar,
  }) as HTMLButtonElement;
}

describe("flujo: validaciones que terminan tarde", () => {
  it("quitar un archivo mientras se valida otro no lo vuelve a traer", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={deTres} />);
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "a.pdf" }),
    );
    await screen.findByText("a.pdf");

    const lento = pdfLento("b.pdf");
    fireEvent.drop(zonaDeSoltar(), { dataTransfer: { files: [lento.pdf] } });
    await usuario.click(
      screen.getByRole("button", { name: textos.subida.quitar("a.pdf", 1, 1) }),
    );
    expect(screen.queryByText("a.pdf")).toBeNull();

    await act(async () => lento.soltar());

    expect(await screen.findByText("b.pdf")).toBeTruthy();
    expect(screen.queryByText("a.pdf")).toBeNull();
  });

  it("procesar y empezar de nuevo mientras se valida descartan esa validación", async () => {
    const usuario = userEvent.setup();
    const { herramienta, llamadas } = conRegistro();
    render(<Flujo herramienta={herramienta} />);
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "a.pdf" }),
    );
    await screen.findByText("a.pdf");

    const lento = pdfLento("b.pdf");
    fireEvent.drop(zonaDeSoltar(), { dataTransfer: { files: [lento.pdf] } });
    await usuario.click(botonProcesar());
    await screen.findByRole("link", { name: textos.flujo.descargar });
    // Se procesa la lista que había al pulsar, sin el archivo a medio validar.
    expect(llamadas.map(({ nombres }) => nombres)).toEqual([["a.pdf"]]);

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    await act(async () => lento.soltar());

    expect(screen.queryByText("a.pdf")).toBeNull();
    expect(screen.queryByText("b.pdf")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("");
    expect(screen.getByRole("alert").textContent).toBe("");
    expect(botonProcesar().disabled).toBe(true);
  });
});

function EnActividad({
  visible,
  herramienta,
}: {
  visible: boolean;
  herramienta: HerramientaNavegador<Record<string, never>>;
}) {
  return (
    <Activity mode={visible ? "visible" : "hidden"}>
      <Flujo herramienta={herramienta} />
    </Activity>
  );
}

describe("flujo: la página oculta por Next (Activity)", () => {
  it("al volver no queda el resultado ni los nombres, y la URL se ha liberado", async () => {
    const usuario = userEvent.setup();
    const liberar = vi.spyOn(URL, "revokeObjectURL");
    const { rerender } = render(
      <EnActividad herramienta={ejemploNavegador} visible />,
    );
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "informe.pdf" }),
    );
    await screen.findByText("informe.pdf");
    await usuario.click(botonProcesar());
    const url = (
      await screen.findByRole("link", { name: textos.flujo.descargar })
    ).getAttribute("href");

    rerender(<EnActividad herramienta={ejemploNavegador} visible={false} />);
    rerender(<EnActividad herramienta={ejemploNavegador} visible />);

    expect(liberar).toHaveBeenCalledWith(url);
    expect(
      screen.queryByRole("link", { name: textos.flujo.descargar }),
    ).toBeNull();
    expect(document.body.textContent).not.toContain("informe");
    expect(campoDeArchivos()).toBeTruthy();
    expect(botonProcesar().disabled).toBe(true);
  });

  it("ocultarla en mitad del procesado lo cancela y al volver no sigue «Procesando…»", async () => {
    const usuario = userEvent.setup();
    const crear = vi.spyOn(URL, "createObjectURL");
    const fin = aplazada<Resultado>();
    const { herramienta, llamadas } = conRegistro(() => fin.promesa);
    const { rerender } = render(
      <EnActividad herramienta={herramienta} visible />,
    );
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "informe.pdf" }),
    );
    await screen.findByText("informe.pdf");
    await usuario.click(botonProcesar());
    await waitFor(() => expect(llamadas).toHaveLength(1));

    rerender(<EnActividad herramienta={herramienta} visible={false} />);
    rerender(<EnActividad herramienta={herramienta} visible />);
    await act(async () => fin.resolver(resultadoDePrueba()));

    expect(llamadas[0]?.contexto.senal?.aborted).toBe(true);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("");
    expect(
      screen.queryByRole("link", { name: textos.flujo.descargar }),
    ).toBeNull();
    expect(crear).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toContain("informe");
  });
});

describe("flujo: accesibilidad", () => {
  it("al procesar, el foco pasa al texto «Procesando…»", async () => {
    const usuario = userEvent.setup();
    const fin = aplazada<Resultado>();
    const { herramienta } = conRegistro(() => fin.promesa);
    render(<Flujo herramienta={herramienta} />);
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "informe.pdf" }),
    );
    await screen.findByText("informe.pdf");

    await usuario.click(botonProcesar());

    await screen.findByRole("progressbar");
    expect(document.activeElement).toBe(
      screen.getByText(textos.flujo.procesando, {
        selector: "[tabindex='-1']",
      }),
    );
    await act(async () => fin.resolver(resultadoDePrueba()));
  });

  it("el mismo aviso dos veces seguidas se vuelve a anunciar (nodo nuevo)", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "a.pdf" }),
    );
    await screen.findByText("a.pdf");
    const primero = screen.getByRole("status").firstElementChild;
    await usuario.upload(
      campoDeArchivos(),
      crearPdfDePrueba({ nombre: "b.pdf" }),
    );
    await screen.findByText("b.pdf");
    const segundo = screen.getByRole("status").firstElementChild;

    expect(segundo?.textContent).toBe(textos.subida.anadidos(1));
    expect(segundo?.textContent).toBe(primero?.textContent);
    expect(segundo).not.toBe(primero);
  });

  it("el mismo rechazo dos veces seguidas se vuelve a anunciar (nodo nuevo)", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={ejemploNavegador} />);

    await usuario.upload(campoDeArchivos(), ejecutableDisfrazado());
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).not.toBe(""),
    );
    const primero = screen.getByRole("alert").firstElementChild;
    await usuario.upload(campoDeArchivos(), ejecutableDisfrazado());
    await waitFor(() =>
      expect(screen.getByRole("alert").firstElementChild).not.toBe(primero),
    );

    expect(screen.getByRole("alert").textContent).toContain(
      textos.subida.rechazos.noEsPdf("virus.pdf"),
    );
  });

  it("la región de alerta sigue en el árbol aunque esté vacía", () => {
    render(<Flujo herramienta={ejemploNavegador} />);
    const alerta = screen.getByRole("alert");
    expect(alerta.textContent).toBe("");
    expect(alerta.className.split(/\s+/)).not.toContain("empty:hidden");
    expect(alerta.className.split(/\s+/)).not.toContain("hidden");
  });
});
