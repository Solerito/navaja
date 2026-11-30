import {
  PDFArray,
  PDFDict,
  type PDFDocument,
  PDFName,
  type PDFObject,
  PDFRef,
} from "@cantoo/pdf-lib";
import { FalloUnion } from "./fallo";

const KIDS = PDFName.of("Kids");
const PAGES = PDFName.of("Pages");
/** Los árboles reales tienen pocos niveles; más que esto es un archivo dañado. */
const PROFUNDIDAD_MAXIMA = 64;

/**
 * Recorre el árbol de páginas por su cuenta y comprueba que pdf-lib ve las
 * mismas páginas. pdf-lib se salta en silencio lo que no entiende (una hoja
 * sin `/Type /Page`, un `/Kids` que apunta a un objeto que no está, un
 * archivo cortado): unir así daría un PDF al que le faltan páginas sin avisar.
 * Como pdf.js, aquí es página todo nodo sin `/Kids`. Si no cuadra, el
 * archivo está dañado (`pdf-danado`; el motor añade cuál es).
 *
 * Un nodo intermedio que aparece dos veces también es `pdf-danado`, como en
 * el servidor: si no, un árbol de 2 KB con cada nivel repetido en sus dos
 * ramas y sin hojas obligaría a 2^64 visitas sin llegar nunca al tope.
 */
export function comprobarArbolDePaginas(
  documento: PDFDocument,
  paginasMaximas: number,
): void {
  const { context } = documento;
  const raiz = context.trailerInfo.Root;
  const catalogo = raiz === undefined ? undefined : context.lookup(raiz);
  if (!(catalogo instanceof PDFDict)) {
    throw new FalloUnion("pdf-danado");
  }

  let hojas = 0;
  const intermedios = new Set<PDFDict>();
  const visitar = (entrada: PDFObject | undefined, profundidad: number) => {
    const nodo = entrada instanceof PDFRef ? context.lookup(entrada) : entrada;
    if (
      !(nodo instanceof PDFDict) ||
      intermedios.has(nodo) ||
      profundidad > PROFUNDIDAD_MAXIMA
    ) {
      throw new FalloUnion("pdf-danado");
    }
    const hijos = nodo.lookup(KIDS);
    if (!(hijos instanceof PDFArray)) {
      hojas += 1;
      if (hojas > paginasMaximas) {
        throw new FalloUnion("demasiadas-paginas");
      }
      return;
    }
    intermedios.add(nodo);
    for (let indice = 0; indice < hijos.size(); indice++) {
      visitar(hijos.get(indice), profundidad + 1);
    }
  };
  visitar(catalogo.get(PAGES), 0);

  if (hojas !== documento.getPageCount()) {
    throw new FalloUnion("pdf-danado");
  }
}
