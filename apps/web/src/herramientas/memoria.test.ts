import { afterEach, describe, expect, it, vi } from "vitest";
import type { Ficha, IdHerramienta } from "./contrato";
import {
  avisarPorMemoria,
  type Equipo,
  esFaltaDeMemoria,
  leerEquipo,
} from "./memoria";

afterEach(() => {
  vi.unstubAllGlobals();
});

const MB = 1024 * 1024;

describe("esFaltaDeMemoria", () => {
  it.each([
    ["Chrome", new RangeError("Array buffer allocation failed")],
    ["Safari", new RangeError("Out of memory")],
    ["Firefox", new RangeError("out of memory")],
    [
      "Firefox, InternalError",
      Object.assign(new Error("allocation size overflow"), {
        name: "InternalError",
      }),
    ],
  ])("reconoce la de %s", (_navegador, error) => {
    expect(esFaltaDeMemoria(error)).toBe(true);
  });

  it.each([
    [
      "una pila demasiado honda",
      new RangeError("Maximum call stack size exceeded"),
    ],
    [
      "una longitud imposible",
      new RangeError("Invalid typed array length: -1"),
    ],
    ["un error normal que habla de memoria", new Error("out of memory")],
    ["un TypeError", new TypeError("Array buffer allocation failed")],
    ["una cadena", "out of memory"],
    ["nada", undefined],
  ])("no confunde %s con falta de memoria", (_caso, error) => {
    expect(esFaltaDeMemoria(error)).toBe(false);
  });
});

/** Ficha con aviso: 32 MB por GB, 96 MB sin dato. */
const ficha: Ficha = {
  id: "de-prueba" as IdHerramienta,
  donde: "navegador",
  entrada: { minimoArchivos: 1, maximoArchivos: 20 },
  limites: { tamanoMaximoBytes: 50 * MB, paginasMaximas: 500 },
  avisoMemoria: { bytesPorGb: 32 * MB, bytesSinDato: 96 * MB },
};

/** Archivos falsos: solo cuenta su tamaño. */
function archivos(...tamanos: number[]): Blob[] {
  return tamanos.map((size) => ({ size }) as Blob);
}

describe("avisarPorMemoria", () => {
  it("sin aviso en la ficha no avisa nunca", () => {
    const { avisoMemoria: _, ...sinAviso } = ficha;
    expect(
      avisarPorMemoria(sinAviso, archivos(200 * MB), {
        memoriaGb: 0.25,
        tactil: true,
      }),
    ).toBe(false);
  });

  it.each([
    [2, 64 * MB, false],
    [2, 64 * MB + 1, true],
    [4, 128 * MB, false],
    [4, 128 * MB + 1, true],
    [0.5, 16 * MB + 1, true],
    [8, 200 * MB, false],
  ])("con %i GB y %i bytes: %s", (memoriaGb, total, esperado) => {
    // Repartido en dos archivos: cuenta la suma.
    const mitad = Math.floor(total / 2);
    expect(
      avisarPorMemoria(ficha, archivos(mitad, total - mitad), {
        memoriaGb,
        tactil: false,
      }),
    ).toBe(esperado);
  });

  it("con el dato de memoria, la pantalla táctil no cambia nada", () => {
    expect(
      avisarPorMemoria(ficha, archivos(100 * MB), {
        memoriaGb: 8,
        tactil: true,
      }),
    ).toBe(false);
  });

  it.each([
    [{ tactil: true }, 96 * MB, false],
    [{ tactil: true }, 96 * MB + 1, true],
    [{ tactil: false }, 200 * MB, false],
  ] satisfies [Equipo, number, boolean][])(
    "sin dato de memoria (%o) y %i bytes: %s",
    (equipo, total, esperado) => {
      expect(avisarPorMemoria(ficha, archivos(total), equipo)).toBe(esperado);
    },
  );
});

describe("leerEquipo", () => {
  function simular(deviceMemory: unknown, tactil: boolean) {
    vi.stubGlobal("navigator", { deviceMemory });
    vi.stubGlobal("matchMedia", (consulta: string) => ({
      matches: tactil && consulta === "(pointer: coarse)",
    }));
  }

  it("lee navigator.deviceMemory y si el puntero es un dedo", () => {
    simular(4, true);
    expect(leerEquipo()).toEqual({ memoriaGb: 4, tactil: true });
  });

  it.each([undefined, 0, -1, Number.NaN, "4"])(
    "descarta un deviceMemory que no sirve (%s)",
    (deviceMemory) => {
      simular(deviceMemory, false);
      expect(leerEquipo()).toEqual({ tactil: false });
    },
  );

  it("sin navigator ni matchMedia no falla", () => {
    vi.stubGlobal("navigator", undefined);
    vi.stubGlobal("matchMedia", undefined);
    expect(leerEquipo()).toEqual({ tactil: false });
  });
});
