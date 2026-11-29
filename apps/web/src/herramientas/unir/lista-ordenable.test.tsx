// @vitest-environment happy-dom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Activity } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Flujo } from "@/componentes/flujo-herramienta";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { unir } from ".";
import { generarMiniatura } from "./miniatura-pdf";

// pdf.js necesita un lienzo de verdad: aquí se simula la miniatura.
vi.mock("./miniatura-pdf", () => ({ generarMiniatura: vi.fn() }));
const miniatura = vi.mocked(generarMiniatura);

let contadorUrl = 0;

beforeEach(() => {
  contadorUrl = 0;
  miniatura.mockResolvedValue(new Blob(["png"], { type: "image/png" }));
  vi.spyOn(URL, "createObjectURL").mockImplementation(
    () => `blob:miniatura-${++contadorUrl}`,
  );
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const NOMBRES = ["a.pdf", "b.pdf", "c.pdf"];

/** Elige tres PDF y espera a que aparezca la lista ordenable (se carga aparte). */
async function conTresArchivos() {
  const usuario = userEvent.setup();
  const vista = render(<Flujo herramienta={unir} />);
  await usuario.upload(
    screen.getByLabelText(/^Elige/),
    NOMBRES.map((nombre) => crearPdfDePrueba({ nombre })),
  );
  // La primera carga del `lazy()` puede pasar de 1 s con toda la batería en
  // marcha (tras el build de `npm run verificar`).
  await screen.findByRole(
    "heading",
    { name: textos.orden.titulo },
    { timeout: 5000 },
  );
  return { usuario, vista };
}

/** Nombres en el orden en que se ven. */
function orden(): string[] {
  const lista = screen.getByRole("heading", { name: textos.orden.titulo })
    .parentElement as HTMLElement;
  return within(lista)
    .getAllByRole("listitem")
    .map(
      (fila) =>
        NOMBRES.find((nombre) => fila.textContent?.includes(nombre)) ?? "",
    );
}

/** Lo último que ha anunciado dnd-kit en su propia región viva. */
function anuncioDndKit(): string {
  return document.querySelector('[id^="DndLiveRegion"]')?.textContent ?? "";
}

function esperarVuelta(): Promise<void> {
  return act(() => new Promise<void>((resolver) => setTimeout(resolver, 0)));
}

/** happy-dom no calcula posiciones: cada fila ocupa 80 px según su orden. */
function simularPosiciones() {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      const fila = this.closest("li[data-id]");
      const indice =
        fila?.parentElement === null || fila === null
          ? 0
          : Array.from(fila.parentElement.children).indexOf(fila);
      return DOMRect.fromRect({
        x: 0,
        y: indice * 80,
        width: 320,
        height: 72,
      });
    },
  );
}

function boton(nombre: string): HTMLButtonElement {
  return screen.getByRole("button", { name: nombre }) as HTMLButtonElement;
}

/** La región de estado del flujo; dnd-kit tiene la suya, que es «assertive». */
function estado(): string {
  const region = screen
    .getAllByRole("status")
    .find((nodo) => nodo.getAttribute("aria-live") === "polite");
  return region?.textContent ?? "";
}

describe("lista ordenable de unir", () => {
  it("muestra los archivos en el orden elegido, con su asa y sus botones", async () => {
    await conTresArchivos();
    expect(orden()).toEqual(NOMBRES);
    expect(boton(textos.orden.asa("a.pdf", 1, 3))).toBeTruthy();
    expect(boton(textos.orden.subir("a.pdf", 1, 3)).disabled).toBe(true);
    expect(boton(textos.orden.bajar("a.pdf", 1, 3)).disabled).toBe(false);
    expect(boton(textos.orden.bajar("c.pdf", 3, 3)).disabled).toBe(true);
  });

  it("el asa se presenta en español, no con el rol en inglés de dnd-kit", async () => {
    await conTresArchivos();
    const asa = boton(textos.orden.asa("a.pdf", 1, 3));
    expect(asa.getAttribute("aria-roledescription")).toBe(textos.orden.rolAsa);
    const idDescripcion = asa.getAttribute("aria-describedby") ?? "";
    expect(document.getElementById(idDescripcion)?.textContent).toBe(
      textos.orden.instruccionesLector,
    );
  });

  it("bajar y subir con los botones cambian el orden y lo anuncian", async () => {
    const { usuario } = await conTresArchivos();

    await usuario.click(boton(textos.orden.bajar("a.pdf", 1, 3)));
    expect(orden()).toEqual(["b.pdf", "a.pdf", "c.pdf"]);
    expect(estado()).toBe(textos.subida.movido("a.pdf", 2, 3));

    await usuario.click(boton(textos.orden.subir("c.pdf", 3, 3)));
    expect(orden()).toEqual(["b.pdf", "c.pdf", "a.pdf"]);
    expect(estado()).toBe(textos.subida.movido("c.pdf", 2, 3));
  });

  it("al llegar a un extremo, el foco pasa al otro botón del mismo archivo", async () => {
    const { usuario } = await conTresArchivos();

    await usuario.click(boton(textos.orden.bajar("b.pdf", 2, 3)));
    expect(orden()).toEqual(["a.pdf", "c.pdf", "b.pdf"]);
    // «Bajar» queda desactivado: el foco no se pierde.
    expect(document.activeElement).toBe(
      boton(textos.orden.subir("b.pdf", 3, 3)),
    );

    await usuario.click(boton(textos.orden.subir("b.pdf", 3, 3)));
    expect(document.activeElement).toBe(
      boton(textos.orden.subir("b.pdf", 2, 3)),
    );
  });

  it("con el teclado: espacio coge, flecha abajo mueve y espacio suelta", async () => {
    simularPosiciones();
    await conTresArchivos();
    const asa = boton(textos.orden.asa("a.pdf", 1, 3));
    asa.focus();

    fireEvent.keyDown(asa, { code: "Space", key: " " });
    await waitFor(() =>
      expect(anuncioDndKit()).toBe(textos.orden.anuncios.cogido("a.pdf", 1, 3)),
    );
    // dnd-kit empieza a escuchar las flechas en la siguiente vuelta.
    await esperarVuelta();
    fireEvent.keyDown(document, { code: "ArrowDown", key: "ArrowDown" });
    await waitFor(() =>
      expect(document.body.textContent).toContain(
        textos.orden.anuncios.encima("a.pdf", 2, 3),
      ),
    );
    fireEvent.keyDown(document, { code: "Space", key: " " });

    await waitFor(() => expect(orden()).toEqual(["b.pdf", "a.pdf", "c.pdf"]));
    expect(estado()).toBe(textos.subida.movido("a.pdf", 2, 3));
  });

  it("soltar sin moverlo anuncia que sigue en su sitio", async () => {
    simularPosiciones();
    await conTresArchivos();
    const asa = boton(textos.orden.asa("b.pdf", 2, 3));
    asa.focus();

    fireEvent.keyDown(asa, { code: "Space", key: " " });
    await esperarVuelta();
    fireEvent.keyDown(document, { code: "Space", key: " " });

    await waitFor(() =>
      expect(estado()).toBe(textos.subida.sinMover("b.pdf", 2, 3)),
    );
    expect(orden()).toEqual(NOMBRES);
  });

  it("con el teclado, escape cancela y deja el orden como estaba", async () => {
    await conTresArchivos();
    const asa = boton(textos.orden.asa("b.pdf", 2, 3));
    asa.focus();

    fireEvent.keyDown(asa, { code: "Space", key: " " });
    await esperarVuelta();
    fireEvent.keyDown(document, { code: "Escape", key: "Escape" });

    await waitFor(() =>
      expect(document.body.textContent).toContain(
        textos.orden.anuncios.cancelado("b.pdf", 2, 3),
      ),
    );
    expect(orden()).toEqual(NOMBRES);
  });

  it("quitar un archivo lo saca de la lista", async () => {
    const { usuario } = await conTresArchivos();
    await usuario.click(boton(textos.subida.quitar("b.pdf", 2, 3)));
    expect(orden().filter(Boolean)).toEqual(["a.pdf", "c.pdf"]);
    expect(estado()).toBe(textos.subida.quitado("b.pdf"));
  });
});

describe("miniaturas", () => {
  it("pinta la primera página de cada archivo como imagen local", async () => {
    await conTresArchivos();
    await waitFor(() =>
      expect(
        document.querySelectorAll('[data-estado="lista"] img'),
      ).toHaveLength(3),
    );
    const fuentes = Array.from(document.querySelectorAll("img")).map((img) =>
      img.getAttribute("src"),
    );
    expect(fuentes.every((src) => src?.startsWith("blob:"))).toBe(true);
    // Decorativas: el nombre ya va al lado.
    expect(
      Array.from(document.querySelectorAll("img")).every(
        (img) => img.getAttribute("alt") === "",
      ),
    ).toBe(true);
  });

  it("si una miniatura falla queda un hueco neutro y se puede unir igual", async () => {
    miniatura.mockRejectedValueOnce(new Error("PDF ilegible"));
    await conTresArchivos();
    await waitFor(() =>
      expect(document.querySelectorAll('[data-estado="fallo"]')).toHaveLength(
        1,
      ),
    );
    expect(boton(textos.flujo.procesar).disabled).toBe(false);
  });

  it("libera las URL de las miniaturas al quitar el archivo", async () => {
    const { usuario } = await conTresArchivos();
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalledTimes(3));
    await usuario.click(boton(textos.subida.quitar("a.pdf", 1, 3)));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:miniatura-1");
  });

  it("al ocultarse la página con <Activity> se vacía la lista y se liberan todas", async () => {
    const usuario = userEvent.setup();
    const { rerender } = render(
      <Activity mode="visible">
        <Flujo herramienta={unir} />
      </Activity>,
    );
    await usuario.upload(
      screen.getByLabelText(/^Elige/),
      NOMBRES.map((nombre) => crearPdfDePrueba({ nombre })),
    );
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalledTimes(3));

    await act(async () => {
      rerender(
        <Activity mode="hidden">
          <Flujo herramienta={unir} />
        </Activity>,
      );
    });
    for (let i = 1; i <= 3; i++) {
      expect(URL.revokeObjectURL).toHaveBeenCalledWith(`blob:miniatura-${i}`);
    }

    await act(async () => {
      rerender(
        <Activity mode="visible">
          <Flujo herramienta={unir} />
        </Activity>,
      );
    });
    expect(
      screen.queryByRole("heading", { name: textos.orden.titulo }),
    ).toBeNull();
    expect(document.querySelectorAll("img")).toHaveLength(0);
  });
});
