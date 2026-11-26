/**
 * Motor de la unión. Solo se carga dentro del worker (o con `import()` donde
 * no hay worker), así que `@cantoo/pdf-lib` nunca llega a las páginas.
 */
import { PDFDocument } from "@cantoo/pdf-lib";
import { comprobarArbolDePaginas } from "./arbol";
import { FalloUnion } from "./fallo";
import { Formularios } from "./formularios";
import { limpiarPagina, quitarObjetosSueltos } from "./limpieza";

export { FalloUnion } from "./fallo";

export interface OpcionesUnion {
  /** Páginas que puede tener el resultado, sumando todos los archivos. */
  readonly paginasMaximas: number;
  readonly avisarProgreso?: (fraccion: number) => void;
  readonly senal?: AbortSignal;
}

/**
 * Une los PDF en el orden recibido con `@cantoo/pdf-lib` (ver la decisión
 * 0004). Del original solo pasan las páginas y sus formularios:
 * - No se copian los metadatos del documento (`Info`, XMP) ni se añaden los
 *   de pdf-lib.
 * - De cada página se quitan sus metadatos, los datos privados de la
 *   aplicación que la creó, su miniatura y las acciones automáticas, y de sus
 *   anotaciones las acciones con JavaScript (ver `limpieza.ts`).
 * - Si un archivo no se puede leer entero, falla: nunca un resultado al que
 *   le falten páginas (ver `arbol.ts`).
 */
export async function unirPdf(
  entradas: readonly ArrayBuffer[],
  { paginasMaximas, avisarProgreso, senal }: OpcionesUnion,
): Promise<Uint8Array> {
  const salida = await PDFDocument.create({ updateMetadata: false });
  const formularios = new Formularios(salida);
  let paginas = 0;
  for (const [indice, bytes] of entradas.entries()) {
    senal?.throwIfAborted();
    const origen = await PDFDocument.load(bytes, { updateMetadata: false });
    paginas += origen.getPageCount();
    if (paginas > paginasMaximas) {
      throw new FalloUnion("demasiadas-paginas");
    }
    comprobarArbolDePaginas(origen, paginasMaximas);
    const copiadas = await salida.copyPages(origen, origen.getPageIndices());
    for (const pagina of copiadas) {
      limpiarPagina(pagina);
      salida.addPage(pagina);
    }
    formularios.anadir(origen, copiadas);
    // Guardar cuenta como un paso más.
    avisarProgreso?.((indice + 1) / (entradas.length + 1));
  }
  if (paginas === 0) {
    // pdf-lib añadiría una página en blanco: mejor fallar que inventar.
    throw new FalloUnion("desconocido");
  }
  formularios.cerrar();
  quitarObjetosSueltos(salida);
  senal?.throwIfAborted();
  const resultado = await salida.save({
    addDefaultPage: false,
    updateFieldAppearances: false,
  });
  avisarProgreso?.(1);
  return resultado;
}
