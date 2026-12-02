// @vitest-environment happy-dom
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Activity, useEffect } from "react";
import { afterEach, describe, expect, it } from "vitest";
import type {
  HerramientaNavegador,
  PropiedadesVistaResultado,
  Resultado,
} from "@/herramientas/contrato";
import { herramientaDePrueba } from "@/herramientas/pruebas/herramienta-de-prueba";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { Flujo } from "./flujo-herramienta";

/** La vista del resultado que una herramienta puede pintar debajo de la descarga. */

afterEach(cleanup);

const montadas: Resultado[] = [];
const desmontadas: Resultado[] = [];

function VistaDePrueba({ resultado }: PropiedadesVistaResultado) {
  useEffect(() => {
    montadas.push(resultado);
    return () => {
      desmontadas.push(resultado);
    };
  }, [resultado]);
  return <p data-testid="vista">{resultado.datos.size}</p>;
}

const conVista: HerramientaNavegador<Record<string, never>> = {
  ...herramientaDePrueba,
  VistaResultado: VistaDePrueba,
};

async function procesar(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.upload(
    screen.getByLabelText(/^Elige/) as HTMLInputElement,
    crearPdfDePrueba({ nombre: "informe.pdf", tamano: 2048 }),
  );
  await screen.findByText("informe.pdf");
  await usuario.click(
    screen.getByRole("button", { name: textos.flujo.procesar }),
  );
}

describe("flujo: vista del resultado", () => {
  it("pinta la vista con el resultado que se descarga y la suelta al volver a empezar", async () => {
    montadas.length = 0;
    desmontadas.length = 0;
    const usuario = userEvent.setup();
    render(<Flujo herramienta={conVista} />);
    await procesar(usuario);

    const vista = await screen.findByTestId("vista");
    expect(vista.textContent).toBe("2048");
    expect(montadas).toHaveLength(1);
    expect(montadas[0].datos).toBeInstanceOf(Blob);
    expect(montadas[0].nombre).toBe("informe-copia.pdf");

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    expect(screen.queryByTestId("vista")).toBeNull();
    expect(desmontadas).toEqual(montadas);
  });

  it("al ocultar la página con <Activity> también la suelta", async () => {
    montadas.length = 0;
    desmontadas.length = 0;
    const usuario = userEvent.setup();
    const { rerender } = render(
      <Activity mode="visible">
        <Flujo herramienta={conVista} />
      </Activity>,
    );
    await procesar(usuario);
    await screen.findByTestId("vista");
    await act(async () => {
      rerender(
        <Activity mode="hidden">
          <Flujo herramienta={conVista} />
        </Activity>,
      );
    });
    expect(desmontadas).toHaveLength(1);
    await act(async () => {
      rerender(
        <Activity mode="visible">
          <Flujo herramienta={conVista} />
        </Activity>,
      );
    });
    // Al volver, el flujo está a cero: ni resultado ni vista.
    expect(screen.queryByTestId("vista")).toBeNull();
    expect(
      screen.queryByRole("link", { name: textos.flujo.descargar }),
    ).toBeNull();
  });

  it("sin vista, solo la descarga", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={herramientaDePrueba} />);
    await procesar(usuario);
    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(screen.queryByTestId("vista")).toBeNull();
  });
});
