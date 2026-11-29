// @vitest-environment happy-dom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { FlujoHerramienta } from "@/componentes/flujo-herramienta";
import { textos } from "@/textos/es";

afterEach(cleanup);

describe("página de pdf-a-markdown", () => {
  it("antes de subir dice qué PDF no admite y qué se descarga", () => {
    render(<FlujoHerramienta id="pdf-a-markdown" />);
    expect(
      screen.getByText(textos.opciones["pdf-a-markdown"].antesDeSubir(300)),
    ).toBeTruthy();
  });
});
