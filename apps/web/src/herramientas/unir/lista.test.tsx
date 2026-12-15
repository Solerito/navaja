// @vitest-environment happy-dom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Flujo } from "@/componentes/flujo-herramienta";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { unir } from ".";

// Como si la descarga del trozo de la lista ordenable fallara.
vi.mock("./lista-ordenable", () => {
  throw new Error("Sin conexión");
});

afterEach(() => {
  cleanup();
});

describe("si no carga la lista ordenable", () => {
  it("queda la lista genérica y se puede seguir", async () => {
    const usuario = userEvent.setup();
    render(<Flujo herramienta={unir} />);
    await usuario.upload(
      screen.getByLabelText(/^Elige/),
      ["a.pdf", "b.pdf"].map((nombre) => crearPdfDePrueba({ nombre })),
    );

    expect(
      await screen.findByRole("heading", { name: textos.subida.tituloLista }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("heading", { name: textos.orden.titulo }),
    ).toBeNull();
    expect(screen.getByText("a.pdf")).toBeTruthy();
    expect(
      (
        screen.getByRole("button", {
          name: textos.flujo.procesar,
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
  });
});
