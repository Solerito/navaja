/**
 * Memoria del equipo: reconocer que el navegador se ha quedado sin ella y
 * avisar antes de empezar cuando los archivos pueden no caber. Sin textos ni
 * dependencias, para que también lo pueda usar el worker de una herramienta.
 */
import type { Ficha } from "./contrato";

/**
 * Lo que dicen los motores de JavaScript cuando no pueden reservar memoria:
 * Chrome, «Array buffer allocation failed»; Safari, «Out of memory»; Firefox,
 * «out of memory» o «allocation size overflow».
 */
const MENSAJE_SIN_MEMORIA = /memory|allocation/i;

/**
 * Si un error es que el navegador se ha quedado sin memoria. Los motores no
 * dan otra forma de saberlo que el tipo y el mensaje del error. Solo cuentan
 * `RangeError` e `InternalError` (Firefox) que hablan de memoria: un
 * «Maximum call stack size exceeded» o un «Invalid array length» también son
 * `RangeError`, pero suelen venir de un archivo dañado, no de su tamaño.
 */
export function esFaltaDeMemoria(error: unknown): boolean {
  return (
    error instanceof Error &&
    (error.name === "RangeError" || error.name === "InternalError") &&
    hablaDeMemoria(error.message)
  );
}

/**
 * Si un mensaje de error habla de memoria. Para cuando solo se tiene el
 * mensaje, como en el evento `error` de un worker que muere.
 */
export function hablaDeMemoria(mensaje: string): boolean {
  return MENSAJE_SIN_MEMORIA.test(mensaje);
}

/** Lo que dice el navegador del equipo. Solo sirve para avisar; no sale de aquí. */
export interface Equipo {
  /**
   * GB de memoria según `navigator.deviceMemory`. Solo lo dan los navegadores
   * basados en Chromium, redondeado a la baja y con tope (8 en Chrome).
   */
  readonly memoriaGb?: number;
  /** Si el puntero principal es un dedo. Sin dato de memoria, se trata como un móvil. */
  readonly tactil: boolean;
}

export function leerEquipo(): Equipo {
  if (typeof navigator === "undefined") {
    return { tactil: false };
  }
  const memoria: unknown = (navigator as { deviceMemory?: unknown })
    .deviceMemory;
  const tactil =
    typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
  return typeof memoria === "number" && Number.isFinite(memoria) && memoria > 0
    ? { memoriaGb: memoria, tactil }
    : { tactil };
}

/**
 * Si conviene avisar de que los archivos pueden no caber en la memoria del
 * equipo, según el `avisoMemoria` de la ficha. Es un aviso: no impide nada.
 * Sin dato de memoria (Safari, Firefox) solo se avisa en pantallas táctiles,
 * para no avisar en cualquier ordenador.
 */
export function avisarPorMemoria(
  ficha: Ficha,
  archivos: readonly Blob[],
  equipo: Equipo,
): boolean {
  const { avisoMemoria } = ficha;
  if (avisoMemoria === undefined) {
    return false;
  }
  const total = archivos.reduce((suma, archivo) => suma + archivo.size, 0);
  if (equipo.memoriaGb !== undefined) {
    return total > equipo.memoriaGb * avisoMemoria.bytesPorGb;
  }
  return equipo.tactil && total > avisoMemoria.bytesSinDato;
}
