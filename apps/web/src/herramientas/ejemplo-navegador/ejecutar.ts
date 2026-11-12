import type { Contexto, Resultado } from "../contrato";

export type Opciones = Record<string, never>;

/** Quita solo una extensión `.pdf` final: `Factura 3.5` se queda como está. */
function nombreSinPdf(nombre: string): string {
  return nombre.replace(/\.pdf$/i, "");
}

/** Devuelve el mismo PDF que recibe. Solo sirve para probar el flujo. */
export async function ejecutar(
  archivos: readonly File[],
  _opciones: Opciones,
  contexto: Contexto,
): Promise<Resultado> {
  const [archivo] = archivos;
  if (archivo === undefined) {
    throw new Error("Falta el archivo de entrada.");
  }
  const base = nombreSinPdf(archivo.name);
  const resultado: Resultado = {
    nombre: base === "" ? "copia.pdf" : `${base}-copia.pdf`,
    datos: archivo.slice(0, archivo.size, "application/pdf"),
  };
  contexto.avisarProgreso?.(1);
  return resultado;
}
