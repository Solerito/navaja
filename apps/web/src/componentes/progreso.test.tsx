// @vitest-environment happy-dom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { textos } from "@/textos/es";
import { Progreso } from "./progreso";

afterEach(cleanup);

function barra(): HTMLProgressElement {
  return screen.getByRole("progressbar", {
    name: textos.flujo.progreso,
  }) as HTMLProgressElement;
}

describe("progreso", () => {
  it("sin fracción conocida la barra queda indeterminada", () => {
    render(<Progreso fraccion={null} />);
    expect(barra().hasAttribute("value")).toBe(false);
    expect(screen.getByText(textos.flujo.procesando)).toBeTruthy();
  });

  it.each([0, 0.5, 1])("con fracción %d la barra la refleja", (fraccion) => {
    render(<Progreso fraccion={fraccion} />);
    expect(barra().getAttribute("value")).toBe(String(fraccion));
    expect(barra().getAttribute("max")).toBe("1");
  });
});
