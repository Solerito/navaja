// @vitest-environment happy-dom
import { cleanup, render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { textos } from "@/textos/es";
import { VistaPdfAMarkdown } from "./vista";

// Como si no se pudiera descargar el trozo de la vista (sin conexión, una
// versión nueva del sitio).
vi.mock("./vista-previa", () => {
  throw new Error("Sin conexión");
});

afterEach(cleanup);

describe("vista de pdf-a-markdown, si no se puede cargar", () => {
  it("dice que no se puede mostrar en vez de quedarse en blanco", async () => {
    render(
      <Suspense fallback={null}>
        <VistaPdfAMarkdown
          resultado={{
            nombre: "documento.md",
            datos: new Blob(["# x\n"], { type: "text/markdown" }),
          }}
        />
      </Suspense>,
    );
    expect(
      await screen.findByText(textos.vistaMarkdown.noDisponible),
    ).toBeTruthy();
  });
});
