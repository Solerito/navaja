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
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  type Contexto,
  ErrorHerramienta,
  type HerramientaNavegador,
  type Resultado,
} from "@/herramientas/contrato";
import { herramientaDePrueba as ejemploNavegador } from "@/herramientas/pruebas/herramienta-de-prueba";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { Flujo } from "./flujo-herramienta";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

type Ejecutar = HerramientaNavegador<Record<string, never>>["ejecutar"];

/** La herramienta de ejemplo con otro `ejecutar`, contando cuántas veces se llama. */
function conEjecutar(ejecutar: Ejecutar) {
  const llamadas: Contexto[] = [];
  const herramienta: HerramientaNavegador<Record<string, never>> = {
    ...ejemploNavegador,
    ejecutar: (archivos, opciones, contexto) => {
      llamadas.push(contexto);
      return ejecutar(archivos, opciones, contexto);
    },
  };
  return { herramienta, llamadas };
}

/** Una promesa que se resuelve desde fuera, para controlar cuándo termina la herramienta. */
function aplazada<T>() {
  let resolver!: (valor: T) => void;
  const promesa = new Promise<T>((r) => {
    resolver = r;
  });
  return { promesa, resolver };
}

function resultadoDe(nombre = "salida.pdf"): Resultado {
  return {
    nombre,
    datos: new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
  };
}

function campoDeArchivos(): HTMLInputElement {
  return screen.getByLabelText(/^Elige/) as HTMLInputElement;
}

function botonProcesar(): HTMLButtonElement {
  return screen.getByRole("button", {
    name: textos.flujo.procesar,
  }) as HTMLButtonElement;
}

/** Elige un PDF válido y espera a que esté en la lista. */
async function elegirPdf(
  usuario: ReturnType<typeof userEvent.setup>,
  nombre = "entrada.pdf",
) {
  await usuario.upload(campoDeArchivos(), crearPdfDePrueba({ nombre }));
  await screen.findByText(nombre);
}

describe("flujo: ejecutar", () => {
  it("un doble clic en «Procesar» ejecuta la herramienta una sola vez", async () => {
    const usuario = userEvent.setup();
    const { herramienta, llamadas } = conEjecutar(() =>
      Promise.resolve(resultadoDe()),
    );
    render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);

    await usuario.dblClick(botonProcesar());

    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(llamadas).toHaveLength(1);
  });

  it("dos clics en el mismo instante tampoco la ejecutan dos veces", async () => {
    const usuario = userEvent.setup();
    const { herramienta, llamadas } = conEjecutar(() =>
      Promise.resolve(resultadoDe()),
    );
    render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);

    const boton = botonProcesar();
    fireEvent.click(boton);
    fireEvent.click(boton);

    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(llamadas).toHaveLength(1);
  });

  it("muestra el progreso que avisa la herramienta", async () => {
    const usuario = userEvent.setup();
    const fin = aplazada<Resultado>();
    const { herramienta } = conEjecutar((_a, _o, contexto) => {
      contexto.avisarProgreso?.(0.4);
      return fin.promesa;
    });
    render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);

    await usuario.click(botonProcesar());

    const barra = (await screen.findByRole("progressbar", {
      name: textos.flujo.progreso,
    })) as HTMLProgressElement;
    await waitFor(() => expect(barra.getAttribute("value")).toBe("0.4"));
    // «Procesando…» lo lee el foco: la región de estado no lo repite.
    expect(screen.getByRole("status").textContent).toBe("");
    await act(async () => fin.resolver(resultadoDe()));
  });

  it("un aviso de progreso tardío no saca del resultado", async () => {
    const usuario = userEvent.setup();
    let avisar: ((fraccion: number) => void) | undefined;
    const { herramienta } = conEjecutar((_a, _o, contexto) => {
      avisar = contexto.avisarProgreso;
      return Promise.resolve(resultadoDe());
    });
    render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);
    await usuario.click(botonProcesar());
    await screen.findByRole("link", { name: textos.flujo.descargar });

    act(() => avisar?.(0.3));

    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(
      screen.getByRole("link", { name: textos.flujo.descargar }),
    ).toBeTruthy();
  });
});

describe("flujo: errores", () => {
  it("un ErrorHerramienta de la herramienta se muestra con su mensaje en español", async () => {
    const usuario = userEvent.setup();
    const { herramienta } = conEjecutar(() =>
      Promise.reject(new ErrorHerramienta("demasiado-grande")),
    );
    render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);

    await usuario.click(botonProcesar());

    await screen.findByRole("heading", { name: textos.flujo.tituloError });
    expect(screen.getByRole("alert").textContent).toContain(
      textos.errores["demasiado-grande"],
    );
  });

  it.each<[string, Ejecutar, string]>([
    [
      "lanza un TypeError síncrono",
      () => {
        throw new TypeError(
          "Cannot read properties of undefined (reading 'getPage') at /src/x.ts:12",
        );
      },
      "getPage",
    ],
    [
      "rechaza con una cadena que lleva el nombre del archivo",
      (archivos) => Promise.reject(`fallo leyendo ${archivos[0]?.name}`),
      "entrada.pdf",
    ],
    [
      "rechaza con un objeto cualquiera",
      () => Promise.reject({ detalle: "pila interna" }),
      "pila interna",
    ],
    [
      "devuelve un resultado vacío",
      () =>
        Promise.resolve({
          nombre: "detalle-interno.pdf",
          datos: new Blob([], { type: "application/pdf" }),
        }),
      "detalle-interno",
    ],
  ])(
    "si %s, muestra el mensaje genérico sin detalle interno",
    async (_caso, ejecutar, detalle) => {
      const usuario = userEvent.setup();
      const { herramienta } = conEjecutar(ejecutar);
      render(<Flujo herramienta={herramienta} />);
      await elegirPdf(usuario);

      await usuario.click(botonProcesar());

      await screen.findByRole("heading", { name: textos.flujo.tituloError });
      expect(screen.getByRole("alert").textContent).toContain(
        textos.errores.desconocido,
      );
      expect(document.body.textContent).not.toContain(detalle);
      expect(
        screen.queryByRole("link", { name: textos.flujo.descargar }),
      ).toBeNull();
    },
  );
});

describe("flujo: limpieza", () => {
  it("al desmontar durante el procesado se cancela y no crea ninguna URL", async () => {
    const usuario = userEvent.setup();
    const crear = vi.spyOn(URL, "createObjectURL");
    const errores = vi.spyOn(console, "error");
    const fin = aplazada<Resultado>();
    const { herramienta, llamadas } = conEjecutar(() => fin.promesa);
    const { unmount } = render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);
    await usuario.click(botonProcesar());
    await waitFor(() => expect(llamadas).toHaveLength(1));

    unmount();
    await act(async () => fin.resolver(resultadoDe()));

    expect(llamadas[0]?.senal?.aborted).toBe(true);
    expect(crear).not.toHaveBeenCalled();
    expect(errores).not.toHaveBeenCalled();
  });

  it("«Empezar de nuevo» libera la URL del resultado", async () => {
    const usuario = userEvent.setup();
    const liberar = vi.spyOn(URL, "revokeObjectURL");
    const { herramienta } = conEjecutar(() => Promise.resolve(resultadoDe()));
    render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);
    await usuario.click(botonProcesar());
    const url = (
      await screen.findByRole("link", { name: textos.flujo.descargar })
    ).getAttribute("href");
    expect(liberar).not.toHaveBeenCalled();

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );

    expect(liberar).toHaveBeenCalledExactlyOnceWith(url);
  });

  it("al salir de la página con el resultado listo se libera su URL", async () => {
    const usuario = userEvent.setup();
    const liberar = vi.spyOn(URL, "revokeObjectURL");
    const { herramienta } = conEjecutar(() => Promise.resolve(resultadoDe()));
    const { unmount } = render(<Flujo herramienta={herramienta} />);
    await elegirPdf(usuario);
    await usuario.click(botonProcesar());
    const url = (
      await screen.findByRole("link", { name: textos.flujo.descargar })
    ).getAttribute("href");

    unmount();

    expect(liberar).toHaveBeenCalledExactlyOnceWith(url);
  });

  it("«Empezar de nuevo» tras un error deja la página como recién abierta", async () => {
    const usuario = userEvent.setup();
    const { herramienta, llamadas } = conEjecutar(() =>
      Promise.reject(new Error("x")),
    );
    render(<Flujo herramienta={herramienta} />);
    // Un rechazo previo, para comprobar que tampoco queda.
    await usuario.upload(
      campoDeArchivos(),
      new File(["no"], "malo.pdf", { type: "application/pdf" }),
    );
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).not.toBe(""),
    );
    await elegirPdf(usuario);
    await usuario.click(botonProcesar());
    await screen.findByRole("heading", { name: textos.flujo.tituloError });

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );

    expect(screen.getByRole("alert").textContent).toBe("");
    expect(screen.getByRole("status").textContent).toBe("");
    expect(screen.queryByText(textos.subida.tituloLista)).toBeNull();
    expect(botonProcesar().disabled).toBe(true);
    expect(document.activeElement).toBe(campoDeArchivos());

    // Y se puede volver a usar entera.
    await elegirPdf(usuario, "segunda.pdf");
    await usuario.click(botonProcesar());
    await screen.findByRole("heading", { name: textos.flujo.tituloError });
    expect(llamadas).toHaveLength(2);
  });
});
