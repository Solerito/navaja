// @vitest-environment happy-dom
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Activity } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Herramienta } from "@/herramientas/contrato";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { Flujo, FlujoHerramienta } from "./flujo-herramienta";

/**
 * El flujo con una herramienta de servidor (`comprimir`), con `fetch` simulado:
 * el cliente de la API es el de verdad.
 */

const ID = `${"c".repeat(40)}_-2`;
const URL_TRABAJO = `/api/trabajos/${ID}`;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

function estado(valor: string, extra: Record<string, unknown> = {}) {
  return {
    estado: valor,
    donde: "servidor",
    progreso: null,
    codigo: null,
    aviso: null,
    ...extra,
  };
}

/**
 * Responde a crear, consultar (los estados en orden; el último se repite) y
 * descargar. Respeta la cancelación como el `fetch` de verdad.
 */
function servidorFalso(estados: unknown[], nombre = "comprimido.pdf") {
  let consulta = 0;
  const falso = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.signal?.aborted) {
      throw new DOMException("Abortado", "AbortError");
    }
    if (init?.method === "POST") {
      return json({ id: ID, estado: "en-cola", donde: "servidor" }, 202);
    }
    if (url === `${URL_TRABAJO}/resultado`) {
      return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d]), {
        headers: {
          "Content-Type": "application/pdf",
          "Content-Disposition": `attachment; filename="${nombre}"`,
        },
      });
    }
    return json(estados[Math.min(consulta++, estados.length - 1)]);
  });
  vi.stubGlobal("fetch", falso);
  return falso;
}

function campoDeArchivos(): HTMLInputElement {
  return screen.getByLabelText(/^Elige/) as HTMLInputElement;
}

function botonProcesar(): HTMLButtonElement {
  return screen.getByRole("button", {
    name: textos.flujo.procesar,
  }) as HTMLButtonElement;
}

const niveles = textos.opciones.comprimir.niveles;

async function subirYProcesar(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.upload(
    campoDeArchivos(),
    crearPdfDePrueba({ nombre: "informe.pdf", tamano: 2048 }),
  );
  await screen.findByText("informe.pdf");
  await usuario.click(botonProcesar());
}

describe("flujo de servidor: comprimir", () => {
  it("elige el nivel, sube, espera, descarga y ofrece el resultado", async () => {
    const usuario = userEvent.setup();
    const falso = servidorFalso([estado("terminado")]);
    render(<FlujoHerramienta id="comprimir" />);

    const grupo = screen.getByRole("group", {
      name: textos.opciones.comprimir.titulo,
    });
    expect(grupo).toBeTruthy();
    expect(
      (
        screen.getByRole("radio", {
          name: niveles.media.nombre,
        }) as HTMLInputElement
      ).checked,
    ).toBe(true);
    await usuario.click(
      screen.getByRole("radio", { name: niveles.alta.nombre }),
    );
    await subirYProcesar(usuario);

    const descarga = await screen.findByRole("link", {
      name: textos.flujo.descargar,
    });
    expect(descarga.getAttribute("download")).toBe("comprimido.pdf");
    expect(descarga.getAttribute("href")).toMatch(/^blob:/);
    expect(screen.queryByText(textos.avisos["original-devuelto"])).toBeNull();
    const [url, init] = falso.mock.calls[0];
    expect(url).toBe("/api/trabajos?herramienta=comprimir");
    expect(new Headers(init?.headers).get("X-Navaja-Opciones")).toBe(
      '{"nivel":"alta"}',
    );
    // El nombre del archivo no sale del navegador.
    for (const [url, init] of falso.mock.calls) {
      expect(url).not.toContain("informe");
      expect(JSON.stringify(init?.headers ?? {})).not.toContain("informe");
    }
    expect(falso.mock.calls.at(-1)?.[0]).toBe(`${URL_TRABAJO}/resultado`);
  });

  it("si se devuelve el original, lo explica junto al resultado", async () => {
    const usuario = userEvent.setup();
    servidorFalso(
      [estado("terminado", { aviso: "original-devuelto" })],
      "original.pdf",
    );
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);

    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(screen.getByText(textos.avisos["original-devuelto"])).toBeTruthy();
    // El lector de pantalla también lo oye al terminar, no solo «listo».
    expect(screen.getByRole("status").textContent).toBe(
      `${textos.flujo.resultadoListo} ${textos.avisos["original-devuelto"]}`,
    );
    expect(screen.getByText("original.pdf")).toBeTruthy();
  });

  it("cancelar para el trabajo, lo borra en el servidor y deja el archivo elegido", async () => {
    const usuario = userEvent.setup();
    const falso = servidorFalso([estado("en-cola")]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(
        textos.flujo.etapas["en-cola"],
      ),
    );

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.cancelar }),
    );

    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(botonProcesar().disabled).toBe(false);
    expect(screen.getByRole("status").textContent).toBe(textos.flujo.cancelado);
    expect(document.activeElement).toBe(campoDeArchivos());
    const borrados = falso.mock.calls.filter(
      ([, init]) => init?.method === "DELETE",
    );
    expect(borrados.map(([url]) => url)).toEqual([URL_TRABAJO]);
  });

  it("mientras espera en la cola lo dice, y luego termina", async () => {
    const usuario = userEvent.setup();
    servidorFalso([estado("en-cola"), estado("terminado")]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);

    // Se ve bajo «Procesando…» y lo anuncia la región de estado.
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(
        textos.flujo.etapas["en-cola"],
      ),
    );
    expect(screen.getAllByText(textos.flujo.etapas["en-cola"]).length).toBe(2);
    expect(screen.getByRole("status").textContent).not.toContain(
      textos.flujo.procesando,
    );
    expect(screen.getByRole("progressbar")).toBeTruthy();
    await screen.findByRole(
      "link",
      { name: textos.flujo.descargar },
      { timeout: 3000 },
    );
  });

  it("si el trabajo falla en el servidor, muestra su error en español", async () => {
    const usuario = userEvent.setup();
    servidorFalso([estado("error", { codigo: "tiempo-agotado" })]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);

    await screen.findByRole("heading", { name: textos.flujo.tituloError });
    expect(screen.getByRole("alert").textContent).toContain(
      textos.errores["tiempo-agotado"],
    );
  });

  it.each([
    "pdf-protegido",
    "pdf-danado",
    "demasiadas-paginas",
    "sin-paginas",
  ] as const)(
    "si la validación del servidor falla con %s, lo explica",
    async (codigo) => {
      const usuario = userEvent.setup();
      servidorFalso([estado("error", { codigo })]);
      render(<FlujoHerramienta id="comprimir" />);
      await subirYProcesar(usuario);

      await screen.findByRole("heading", { name: textos.flujo.tituloError });
      expect(screen.getByRole("alert").textContent).toContain(
        textos.errores[codigo],
      );
    },
  );

  it("si la firma deja de valer, lo explica junto al comprimido", async () => {
    const usuario = userEvent.setup();
    servidorFalso([estado("terminado", { aviso: "firma-invalidada" })]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);

    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(screen.getByText(textos.avisos["firma-invalidada"])).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(
      `${textos.flujo.resultadoListo} ${textos.avisos["firma-invalidada"]}`,
    );
  });

  it("antes de subir dice qué PDF no admite y lo de las firmas", () => {
    render(<FlujoHerramienta id="comprimir" />);
    expect(
      screen.getByText(textos.opciones.comprimir.antesDeSubir(300)),
    ).toBeTruthy();
  });

  it("si la subida se rechaza (cola llena), lo explica", async () => {
    const usuario = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json({ codigo: "cola-llena" }, 503)),
    );
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);

    await screen.findByRole("heading", { name: textos.flujo.tituloError });
    expect(screen.getByRole("alert").textContent).toContain(
      textos.errores["cola-llena"],
    );
  });
});

function EnActividad({
  visible,
  herramienta,
}: {
  visible: boolean;
  herramienta: Herramienta;
}) {
  return (
    <Activity mode={visible ? "visible" : "hidden"}>
      <Flujo herramienta={herramienta} />
    </Activity>
  );
}

describe("flujo de servidor: al salir de la página", () => {
  it("ocultarla (Activity) deja de preguntar por el estado y vuelve a cero", async () => {
    const { comprimir } = await import("@/herramientas/comprimir");
    const usuario = userEvent.setup();
    const falso = servidorFalso([estado("en-cola")]);
    const { rerender } = render(
      <EnActividad herramienta={comprimir} visible />,
    );
    await usuario.click(
      screen.getByRole("radio", { name: niveles.baja.nombre }),
    );
    await subirYProcesar(usuario);
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(
        textos.flujo.etapas["en-cola"],
      ),
    );

    rerender(<EnActividad herramienta={comprimir} visible={false} />);
    const llamadas = falso.mock.calls.length;
    await act(() => new Promise((resolver) => setTimeout(resolver, 1300)));
    expect(falso.mock.calls.length).toBe(llamadas);

    rerender(<EnActividad herramienta={comprimir} visible />);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(document.body.textContent).not.toContain("informe");
    // El nivel elegido también vuelve al de por defecto.
    expect(
      (
        screen.getByRole("radio", {
          name: niveles.media.nombre,
        }) as HTMLInputElement
      ).checked,
    ).toBe(true);
  });

  it("al desmontar deja de preguntar por el estado", async () => {
    const usuario = userEvent.setup();
    const falso = servidorFalso([estado("procesando")]);
    const { unmount } = render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar(usuario);
    await waitFor(() =>
      expect(falso.mock.calls.some(([url]) => url === URL_TRABAJO)).toBe(true),
    );

    unmount();
    const llamadas = falso.mock.calls.length;
    await new Promise((resolver) => setTimeout(resolver, 1300));
    expect(falso.mock.calls.length).toBe(llamadas);
  });
});
