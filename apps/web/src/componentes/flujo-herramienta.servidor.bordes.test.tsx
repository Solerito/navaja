// @vitest-environment happy-dom
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Activity } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { comprimir } from "@/herramientas/comprimir";
import type { EtapaServidor } from "@/herramientas/contrato";
import { crearPdfDePrueba } from "@/herramientas/pruebas/pdf-de-prueba";
import { textos } from "@/textos/es";
import { Flujo, FlujoHerramienta } from "./flujo-herramienta";

/**
 * El flujo de una herramienta de servidor cuando el servidor se porta mal, con
 * temporizadores falsos (el intervalo de consulta es el de verdad, 1 s). El
 * cliente de la API es el de verdad; solo `fetch` es falso.
 */

const ID_1 = `${"e".repeat(40)}_-4`;
const ID_2 = `${"f".repeat(40)}_-5`;
const niveles = textos.opciones.comprimir.niveles;

function json(cuerpo: unknown, estado = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: estado,
    headers: { "Content-Type": "application/json" },
  });
}

function estado(valor: unknown, extra: Record<string, unknown> = {}) {
  return json({
    estado: valor,
    donde: "servidor",
    progreso: null,
    codigo: null,
    aviso: null,
    ...extra,
  });
}

function descarga(nombre: string): Response {
  return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d]), {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="${nombre}"`,
    },
  });
}

type Respuesta = Response | (() => Response | Promise<Response>);

interface Llamada {
  url: string;
  metodo?: string;
  senal?: AbortSignal | null;
  cabeceras: Headers;
}

/**
 * Cada subida crea el trabajo siguiente de `trabajos`; cada uno responde a sus
 * consultas en orden (la última se repite) y a su descarga.
 */
function servidor(
  trabajos: {
    id: string;
    consultas: Respuesta[];
    descarga?: Respuesta;
    subida?: Respuesta;
  }[],
) {
  let creados = 0;
  const vistas = new Map<string, number>();
  const llamadas: Llamada[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      llamadas.push({
        url,
        metodo: init?.method,
        senal: init?.signal,
        cabeceras: new Headers(init?.headers),
      });
      if (init?.signal?.aborted) {
        throw new DOMException("Abortado", "AbortError");
      }
      if (init?.method === "POST") {
        const trabajo = trabajos[Math.min(creados++, trabajos.length - 1)];
        const r =
          trabajo.subida ??
          json({ id: trabajo.id, estado: "en-cola", donde: "servidor" }, 202);
        return typeof r === "function" ? r() : r;
      }
      const trabajo = trabajos.find(({ id }) => url.includes(id));
      if (trabajo === undefined) {
        return json({ codigo: "trabajo-no-encontrado" }, 404);
      }
      if (url.endsWith("/resultado")) {
        const r = trabajo.descarga ?? descarga("comprimido.pdf");
        return typeof r === "function" ? r() : r.clone();
      }
      const n = vistas.get(trabajo.id) ?? 0;
      vistas.set(trabajo.id, n + 1);
      const r = trabajo.consultas[Math.min(n, trabajo.consultas.length - 1)];
      return typeof r === "function" ? r() : r.clone();
    }),
  );
  return {
    llamadas,
    de: (id: string) => llamadas.filter(({ url }) => url.includes(id)),
  };
}

let usuario: ReturnType<typeof userEvent.setup>;

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  usuario = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function avanzar(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

async function subirYProcesar(nombre = "informe.pdf") {
  await usuario.upload(
    screen.getByLabelText(/^Elige/),
    crearPdfDePrueba({ nombre, tamano: 2048 }),
  );
  await screen.findByText(nombre);
  await usuario.click(
    screen.getByRole("button", { name: textos.flujo.procesar }),
  );
}

/**
 * Espera a que la primera consulta haya respondido con `etapa`. Así el reloj se
 * adelanta con la espera hasta la siguiente ya en marcha (la herramienta de
 * servidor se carga con `import()` y el primer paso no es inmediato).
 */
async function esperarEtapa(etapa: EtapaServidor) {
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe(
      textos.flujo.etapas[etapa],
    ),
  );
}

async function errorMostrado(): Promise<string> {
  await screen.findByRole("heading", { name: textos.flujo.tituloError });
  return screen.getByRole("alert").textContent ?? "";
}

describe("flujo de servidor: respuestas raras a mitad", () => {
  it("un estado desconocido muestra el error y deja de preguntar", async () => {
    const s = servidor([
      { id: ID_1, consultas: [estado("en-cola"), estado("congelado")] },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar();
    await esperarEtapa("en-cola");
    await avanzar(1000);
    expect(await errorMostrado()).toContain(textos.errores.desconocido);
    const antes = s.llamadas.length;
    await avanzar(10_000);
    expect(s.llamadas.length).toBe(antes);
    expect(s.de(`${ID_1}/resultado`)).toHaveLength(0);
  });

  it("un aviso desconocido muestra el error sin gastar la descarga", async () => {
    const s = servidor([
      {
        id: ID_1,
        consultas: [estado("terminado", { aviso: "aviso-del-futuro" })],
      },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar();
    expect(await errorMostrado()).toContain(textos.errores.desconocido);
    expect(s.de(`${ID_1}/resultado`)).toHaveLength(0);
    expect(screen.queryByRole("link", { name: textos.flujo.descargar })).toBe(
      null,
    );
  });

  it("si el trabajo caduca a mitad (404) lo explica", async () => {
    servidor([
      {
        id: ID_1,
        consultas: [
          estado("en-cola"),
          json({ codigo: "trabajo-no-encontrado" }, 404),
        ],
      },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar();
    await esperarEtapa("en-cola");
    await avanzar(1000);
    expect(await errorMostrado()).toContain(
      textos.errores["trabajo-no-encontrado"],
    );
  });

  it("sin red a mitad muestra el error y «Empezar de nuevo» vuelve a elegir", async () => {
    const s = servidor([
      {
        id: ID_1,
        consultas: [
          estado("procesando", { progreso: 0.5 }),
          () => {
            throw new TypeError("Failed to fetch");
          },
        ],
      },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar();
    await esperarEtapa("procesando");
    await avanzar(1000);
    expect(await errorMostrado()).toContain(textos.errores.desconocido);
    const antes = s.llamadas.length;
    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    expect(screen.getByLabelText(/^Elige/)).toBeTruthy();
    expect(screen.queryByText("informe.pdf")).toBeNull();
    await avanzar(10_000);
    expect(s.llamadas.length).toBe(antes);
  });

  it("con la cola llena al subir lo explica y no pregunta por ningún estado", async () => {
    const s = servidor([
      {
        id: ID_1,
        consultas: [estado("terminado")],
        subida: json({ codigo: "cola-llena" }, 503),
      },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar();
    expect(await errorMostrado()).toContain(textos.errores["cola-llena"]);
    await avanzar(10_000);
    expect(s.llamadas).toHaveLength(1);
  });
});

describe("flujo de servidor: nivel, repetir y después de terminar", () => {
  it("durante el proceso no se puede cambiar el nivel y llega el elegido", async () => {
    const s = servidor([
      { id: ID_1, consultas: [estado("procesando"), estado("terminado")] },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await usuario.click(
      screen.getByRole("radio", { name: niveles.baja.nombre }),
    );
    await subirYProcesar();
    await screen.findByRole("progressbar");
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    await esperarEtapa("procesando");
    await avanzar(1000);
    await screen.findByRole("link", { name: textos.flujo.descargar });
    expect(s.llamadas[0].cabeceras.get("X-Navaja-Opciones")).toBe(
      '{"nivel":"baja"}',
    );
  });

  it("tras el resultado no se hacen más consultas", async () => {
    const s = servidor([
      { id: ID_1, consultas: [estado("en-cola"), estado("terminado")] },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await subirYProcesar();
    await esperarEtapa("en-cola");
    await avanzar(1000);
    await screen.findByRole("link", { name: textos.flujo.descargar });
    const antes = s.llamadas.length;
    await avanzar(10_000);
    expect(s.llamadas.length).toBe(antes);
    expect(s.de(`${ID_1}/resultado`)).toHaveLength(1);
  });

  it("«Empezar de nuevo» y repetir: trabajo nuevo, sin el aviso anterior y con la URL vieja liberada", async () => {
    const revocar = vi.spyOn(URL, "revokeObjectURL");
    const s = servidor([
      {
        id: ID_1,
        consultas: [estado("terminado", { aviso: "original-devuelto" })],
        descarga: descarga("original.pdf"),
      },
      { id: ID_2, consultas: [estado("en-cola"), estado("terminado")] },
    ]);
    render(<FlujoHerramienta id="comprimir" />);
    await usuario.click(
      screen.getByRole("radio", { name: niveles.alta.nombre }),
    );
    await subirYProcesar();
    const primera = await screen.findByRole("link", {
      name: textos.flujo.descargar,
    });
    const urlPrimera = primera.getAttribute("href");
    expect(screen.getByText(textos.avisos["original-devuelto"])).toBeTruthy();
    const llamadasPrimero = s.de(ID_1).length;

    await usuario.click(
      screen.getByRole("button", { name: textos.flujo.empezarDeNuevo }),
    );
    expect(revocar).toHaveBeenCalledWith(urlPrimera);
    // El nivel elegido se conserva para repetir con otro archivo.
    expect(
      (
        screen.getByRole("radio", {
          name: niveles.alta.nombre,
        }) as HTMLInputElement
      ).checked,
    ).toBe(true);

    await subirYProcesar("otro.pdf");
    await avanzar(1000);
    const segunda = await screen.findByRole("link", {
      name: textos.flujo.descargar,
    });
    expect(segunda.getAttribute("download")).toBe("comprimido.pdf");
    expect(screen.queryByText(textos.avisos["original-devuelto"])).toBeNull();
    expect(s.de(ID_1)).toHaveLength(llamadasPrimero);
    const subidas = s.llamadas.filter(({ url }) =>
      url.startsWith("/api/trabajos?"),
    );
    expect(subidas.map((l) => l.cabeceras.get("X-Navaja-Opciones"))).toEqual([
      '{"nivel":"alta"}',
      '{"nivel":"alta"}',
    ]);
  });
});

function EnActividad({ visible }: { visible: boolean }) {
  return (
    <Activity mode={visible ? "visible" : "hidden"}>
      <Flujo herramienta={comprimir} />
    </Activity>
  );
}

describe("flujo de servidor: ocultar la página a mitad de la subida", () => {
  it("la subida que termina tarde no sigue el trabajo ni lo muestra al volver", async () => {
    let terminarSubida: (r: Response) => void = () => {};
    const s = servidor([
      {
        id: ID_1,
        consultas: [estado("terminado")],
        subida: () =>
          new Promise<Response>((resolver) => {
            terminarSubida = resolver;
          }),
      },
    ]);
    const { rerender } = render(<EnActividad visible />);
    await subirYProcesar();
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toBe(
        textos.flujo.etapas.subiendo,
      ),
    );

    rerender(<EnActividad visible={false} />);
    // La respuesta de la subida llega después de ocultar la página.
    await act(async () => {
      terminarSubida(
        json({ id: ID_1, estado: "en-cola", donde: "servidor" }, 202),
      );
    });
    await avanzar(10_000);

    rerender(<EnActividad visible />);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByRole("link", { name: textos.flujo.descargar })).toBe(
      null,
    );
    expect(
      screen.queryByRole("heading", { name: textos.flujo.tituloError }),
    ).toBe(null);
    expect(document.body.textContent).not.toContain("informe");
    // Lo que saliera después de ocultar iba con la señal cancelada: un `fetch`
    // de verdad ni llega a la red. Y la descarga única no se ha gastado. Solo
    // sale, una vez, la petición que borra en el servidor el trabajo creado.
    const despues = s.llamadas.slice(1);
    expect(
      despues.filter(({ metodo }) => metodo === "DELETE").map(({ url }) => url),
    ).toEqual([`/api/trabajos/${ID_1}`]);
    expect(
      despues
        .filter(({ metodo }) => metodo !== "DELETE")
        .every(({ senal }) => senal?.aborted),
    ).toBe(true);
    expect(
      s.de(`${ID_1}/resultado`).filter(({ senal }) => !senal?.aborted),
    ).toHaveLength(0);
  });
});
