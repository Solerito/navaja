import { textos } from "@/textos/es";

const UNIDADES = ["bytes", "kb", "mb", "gb"] as const;
const BASE = 1024;

const cifra = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 1 });

/**
 * Tamaño legible en español: `1,5 MB`, `820 KB`. Base 1024, un decimal como
 * mucho. Nunca devuelve «NaN B».
 */
export function formatearTamano(bytes: number): string {
  // Un valor que no es un número finito (NaN, Infinity) o es negativo cuenta como 0.
  let valor = Number.isFinite(bytes) ? Math.max(bytes, 0) : 0;
  let unidad = 0;
  // Se compara el valor ya redondeado para no acabar en «1024 KB».
  while (unidad < UNIDADES.length - 1 && Math.round(valor * 10) / 10 >= BASE) {
    valor /= BASE;
    unidad += 1;
  }
  return textos.tamanos[UNIDADES[unidad]](cifra.format(valor));
}
