/**
 * Motor de la unión. Solo se carga dentro del worker (o con `import()` donde
 * no hay worker), así que `@cantoo/pdf-lib` nunca llega a las páginas.
 */
import { PDFDocument, type PDFPage } from "@cantoo/pdf-lib";
import { esFaltaDeMemoria } from "../memoria";
import { abrirPdf } from "./abrir";
import { comprobarArbolDePaginas } from "./arbol";
import { FalloUnion } from "./fallo";
import { tieneFirma } from "./firma";
import { Formularios } from "./formularios";
import { limpiarPagina, quitarObjetosSueltos } from "./limpieza";

export { FalloUnion } from "./fallo";

export interface OpcionesUnion {
  /** Páginas que puede tener el resultado, sumando todos los archivos. */
  readonly paginasMaximas: number;
  readonly avisarProgreso?: (fraccion: number) => void;
  readonly senal?: AbortSignal;
}

export interface ResultadoUnion {
  readonly datos: Uint8Array;
  /** Si algún original tenía una firma digital, que en el resultado ya no vale. */
  readonly firmada: boolean;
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
 * - Ningún PDF cifrado se une, tampoco si solo tiene contraseña de
 *   propietario: falla con `pdf-protegido`, como en el servidor (ver
 *   `abrir.ts`).
 * - Un fallo al leer o copiar un archivo lleva su posición, para que la
 *   interfaz diga cuál es (ver `falloDeArchivo`).
 * - Si ningún archivo tiene páginas, falla con `sin-paginas`.
 * - Las firmas digitales no pasan (ver `formularios.ts`); si algún original
 *   tenía una de verdad, se dice en `firmada` (ver `firma.ts`).
 */
export async function unirPdf(
  entradas: readonly ArrayBuffer[],
  { paginasMaximas, avisarProgreso, senal }: OpcionesUnion,
): Promise<ResultadoUnion> {
  const salida = await PDFDocument.create({ updateMetadata: false });
  const formularios = new Formularios(salida);
  let paginas = 0;
  let firmada = false;
  for (const [indice, bytes] of entradas.entries()) {
    senal?.throwIfAborted();
    let origen: PDFDocument;
    let copiadas: PDFPage[];
    try {
      origen = await abrirPdf(bytes);
      // Antes que `getPageCount()`: pdf-lib recorre el árbol entero y crea un
      // objeto por cada hoja, también si es la misma repetida millones de veces.
      // El recorrido propio se para en cuanto pasa de lo que queda del total.
      comprobarArbolDePaginas(origen, paginasMaximas - paginas);
      paginas += origen.getPageCount();
      firmada ||= tieneFirma(origen);
      copiadas = await salida.copyPages(origen, origen.getPageIndices());
    } catch (error) {
      throw falloDeArchivo(error, indice);
    }
    try {
      for (const pagina of copiadas) {
        limpiarPagina(pagina);
        salida.addPage(pagina);
      }
      formularios.anadir(origen, copiadas);
    } catch (error) {
      throw falloDelMotor(error);
    }
    // Guardar cuenta como un paso más.
    avisarProgreso?.((indice + 1) / (entradas.length + 1));
  }
  if (paginas === 0) {
    // pdf-lib añadiría una página en blanco: mejor fallar que inventar. Todos
    // los archivos están vacíos, así que no se señala ninguno.
    throw new FalloUnion("sin-paginas");
  }
  formularios.cerrar();
  quitarObjetosSueltos(salida);
  senal?.throwIfAborted();
  const datos = await salida.save({
    addDefaultPage: false,
    updateFieldAppearances: false,
  });
  avisarProgreso?.(1);
  return { datos, firmada };
}

/**
 * Lo que falla al leer, contar o copiar las páginas de un archivo es culpa de
 * ese archivo: un PDF que pdf-lib no sabe recorrer, aunque haya pasado la
 * lectura, está dañado. Se añade su posición. Las páginas de más y la falta de
 * memoria son del total, no de un archivo.
 */
function falloDeArchivo(error: unknown, archivo: number): unknown {
  if (error instanceof FalloUnion) {
    const deArchivo =
      error.codigo === "pdf-danado" || error.codigo === "pdf-protegido";
    return deArchivo && error.archivo === undefined
      ? new FalloUnion(error.codigo, { archivo, cause: error.cause })
      : error;
  }
  return falloDelMotor(error, archivo);
}

/**
 * Un fallo inesperado. Si viene de leer o copiar un archivo (`archivo`), ese
 * archivo está dañado. Si no (al limpiar las páginas ya copiadas o al rehacer
 * los formularios, que solo trabajan con lo que pdf-lib ya ha leído), es un
 * fallo de Navaja: `desconocido`, sin culpar a ningún archivo.
 */
function falloDelMotor(error: unknown, archivo?: number): unknown {
  if (error instanceof FalloUnion) {
    return error;
  }
  if (esFaltaDeMemoria(error)) {
    return new FalloUnion("sin-memoria", { cause: error });
  }
  if (error instanceof DOMException && error.name === "AbortError") {
    return error;
  }
  return archivo === undefined
    ? new FalloUnion("desconocido", { cause: error })
    : new FalloUnion("pdf-danado", { archivo, cause: error });
}
