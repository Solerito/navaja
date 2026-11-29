import {
  PDFArray,
  PDFDict,
  type PDFDocument,
  PDFName,
  type PDFObject,
  type PDFPage,
  PDFRef,
  PDFStream,
} from "@cantoo/pdf-lib";

/**
 * Lo que cada página puede llevar de su documento de origen y no hace falta
 * para verla: metadatos XMP de la página, datos privados de la aplicación que
 * la creó (`PieceInfo`), acciones al abrirla o cerrarla (`AA`) y una miniatura
 * guardada (`Thumb`, que puede mostrar una versión anterior de la página).
 */
const CLAVES_DE_PAGINA = ["Metadata", "PieceInfo", "AA", "Thumb"].map((clave) =>
  PDFName.of(clave),
);
const ANNOTS = PDFName.of("Annots");
const A = PDFName.of("A");
const AA = PDFName.of("AA");
const S = PDFName.of("S");
const NEXT = PDFName.of("Next");
const PARENT = PDFName.of("Parent");
/**
 * Acciones que se quitan al pulsar: ejecutar JavaScript, abrir un programa o
 * un archivo del equipo (`Launch`), enviar el formulario a una dirección
 * (`SubmitForm`) e importar datos de otro archivo (`ImportData`).
 */
const ACCIONES_QUITADAS = new Set(
  ["JavaScript", "Launch", "SubmitForm", "ImportData"].map((tipo) =>
    PDFName.of(tipo),
  ),
);
/** Una anotación cuelga como mucho de unos pocos campos; más es un ciclo. */
const NIVELES_MAXIMOS = 32;

/** Quita de una página copiada lo que no se ve pero viaja con ella. */
export function limpiarPagina(pagina: PDFPage): void {
  const { node } = pagina;
  for (const clave of CLAVES_DE_PAGINA) {
    node.delete(clave);
  }
  const anotaciones = node.lookup(ANNOTS);
  if (!(anotaciones instanceof PDFArray)) {
    return;
  }
  for (let indice = 0; indice < anotaciones.size(); indice++) {
    const anotacion = anotaciones.lookup(indice);
    if (anotacion instanceof PDFDict) {
      limpiarAnotacion(anotacion);
    }
  }
}

/**
 * En la anotación y en los campos de los que cuelga (si es un widget): fuera
 * las acciones automáticas (`AA`, como formatear o calcular un campo) y la
 * acción al pulsar (`A`) si ella o alguna de las que la siguen es de las de
 * `ACCIONES_QUITADAS`. Un enlace normal se queda.
 */
function limpiarAnotacion(anotacion: PDFDict): void {
  let nodo: PDFDict | undefined = anotacion;
  for (let nivel = 0; nodo !== undefined && nivel < NIVELES_MAXIMOS; nivel++) {
    nodo.delete(AA);
    if (esAccionQuitada(nodo.lookup(A), new Set())) {
      nodo.delete(A);
    }
    const padre: unknown = nodo.lookup(PARENT);
    nodo = padre instanceof PDFDict ? padre : undefined;
  }
}

/** Mira la acción y las que la siguen (`/Next`, un diccionario o una lista). */
function esAccionQuitada(accion: unknown, vistas: Set<PDFDict>): boolean {
  if (accion instanceof PDFArray) {
    return accion
      .asArray()
      .some((_, indice) => esAccionQuitada(accion.lookup(indice), vistas));
  }
  if (!(accion instanceof PDFDict) || vistas.has(accion)) {
    return false;
  }
  vistas.add(accion);
  const tipo = accion.lookup(S);
  return (
    (tipo instanceof PDFName && ACCIONES_QUITADAS.has(tipo)) ||
    esAccionQuitada(accion.lookup(NEXT), vistas)
  );
}

/**
 * Borra los objetos a los que ya no llega nada desde el catálogo. Al copiar
 * una página se copia todo lo que cuelga de ella; quitar después la clave
 * (por ejemplo, `/Metadata`) deja el objeto suelto, y sin esto se escribiría
 * igualmente en el resultado.
 */
export function quitarObjetosSueltos(documento: PDFDocument): void {
  const { context } = documento;
  const alcanzables = new Set<string>();
  const { Root, Info, Encrypt } = context.trailerInfo;
  const pendientes: PDFObject[] = [Root, Info, Encrypt].filter(
    (objeto) => objeto !== undefined,
  );
  for (
    let objeto = pendientes.pop();
    objeto !== undefined;
    objeto = pendientes.pop()
  ) {
    if (objeto instanceof PDFRef) {
      if (!alcanzables.has(objeto.tag)) {
        alcanzables.add(objeto.tag);
        const destino = context.lookup(objeto);
        if (destino !== undefined) {
          pendientes.push(destino);
        }
      }
    } else if (objeto instanceof PDFDict) {
      // Con un bucle: `push(...)` falla con listas de muchos miles de elementos.
      for (const valor of objeto.values()) {
        pendientes.push(valor);
      }
    } else if (objeto instanceof PDFArray) {
      for (const valor of objeto.asArray()) {
        pendientes.push(valor);
      }
    } else if (objeto instanceof PDFStream) {
      pendientes.push(objeto.dict);
    }
  }
  for (const [ref] of context.enumerateIndirectObjects()) {
    if (!alcanzables.has(ref.tag)) {
      context.delete(ref);
    }
  }
}
