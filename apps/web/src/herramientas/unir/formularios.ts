import {
  PDFArray,
  PDFBool,
  PDFDict,
  type PDFDocument,
  PDFHexString,
  PDFName,
  type PDFObject,
  PDFObjectCopier,
  type PDFPage,
  PDFRef,
  PDFString,
} from "@cantoo/pdf-lib";

const ACROFORM = PDFName.of("AcroForm");
const ANNOTS = PDFName.of("Annots");
const SUBTYPE = PDFName.of("Subtype");
const WIDGET = PDFName.of("Widget");
const PARENT = PDFName.of("Parent");
const T = PDFName.of("T");
const DA = PDFName.of("DA");
const DR = PDFName.of("DR");
const FONT = PDFName.of("Font");
const FIELDS = PDFName.of("Fields");
const NEED_APPEARANCES = PDFName.of("NeedAppearances");
const NIVELES_MAXIMOS = 32;

/**
 * Junta los formularios de los PDF unidos. Copiar las páginas copia los
 * widgets y los campos de los que cuelgan, pero no el `/AcroForm` del
 * catálogo, y sin él los campos se ven pero no se pueden rellenar.
 *
 * Por cada original: los campos raíz de sus widgets van a `/Fields`; si un
 * nombre ya lo usaba un archivo anterior, se renombra (`nombre_2`) para que
 * no se mezclen sus valores; el `/DA` del original pasa a sus campos que no
 * tengan uno, y las fuentes de su `/DR` se suman a las del resultado.
 * No se copian las firmas (`SigFlags`): al unir dejan de ser válidas. Si
 * algún original tenía una de verdad, el resultado lleva el aviso
 * `firma-invalidada` (ver `firma.ts`).
 */
export class Formularios {
  private readonly campos: PDFRef[] = [];
  private readonly nombres = new Set<string>();
  private readonly fuentes = new Map<string, PDFObject>();
  private aparienciaPorDefecto: PDFObject | undefined;
  private necesitaApariencias = false;

  constructor(private readonly salida: PDFDocument) {}

  /** Llamar después de copiar las páginas de `origen` a la salida. */
  anadir(origen: PDFDocument, paginas: readonly PDFPage[]): void {
    const formulario = origen.catalog.lookup(ACROFORM);
    if (!(formulario instanceof PDFDict)) {
      return;
    }
    const daOrigen = formulario.lookup(DA);
    this.aparienciaPorDefecto ??= daOrigen;
    if (formulario.lookup(NEED_APPEARANCES) === PDFBool.True) {
      this.necesitaApariencias = true;
    }
    this.sumarFuentes(origen, formulario.lookup(DR));

    const contexto = this.salida.context;
    const nuevas: string[] = [];
    const raices = camposRaiz(paginas);
    // Un nombre renombrado tampoco puede chocar con otro campo de este mismo
    // archivo (`nombre` → `nombre_2` cuando ya trae su propio `nombre_2`).
    const propios = new Set<string>();
    for (const raiz of raices) {
      const campo = contexto.lookup(raiz);
      const nombre =
        campo instanceof PDFDict ? textoDe(campo.lookup(T)) : undefined;
      if (nombre !== undefined) {
        propios.add(nombre);
      }
    }
    for (const raiz of raices) {
      const campo = contexto.lookup(raiz);
      if (!(campo instanceof PDFDict)) {
        continue;
      }
      const nombre = textoDe(campo.lookup(T));
      if (nombre !== undefined) {
        const libre = this.nombreLibre(nombre, propios, nuevas);
        if (libre !== nombre) {
          campo.set(T, PDFHexString.fromText(libre));
        }
        nuevas.push(libre);
      }
      if (daOrigen !== undefined && campo.lookup(DA) === undefined) {
        campo.set(DA, daOrigen);
      }
      this.campos.push(raiz);
    }
    // Los nombres se reservan al acabar el archivo: dentro de uno no se tocan.
    for (const nombre of nuevas) {
      this.nombres.add(nombre);
    }
  }

  /** Pone el `/AcroForm` en el resultado si algún original tenía campos. */
  cerrar(): void {
    if (this.campos.length === 0) {
      return;
    }
    const contexto = this.salida.context;
    const formulario = contexto.obj({});
    formulario.set(FIELDS, contexto.obj(this.campos));
    if (this.fuentes.size > 0) {
      const fuentes = contexto.obj({});
      for (const [nombre, fuente] of this.fuentes) {
        fuentes.set(PDFName.of(nombre), fuente);
      }
      formulario.set(DR, contexto.obj({ Font: fuentes }));
    }
    if (this.aparienciaPorDefecto !== undefined) {
      formulario.set(DA, this.aparienciaPorDefecto);
    }
    if (this.necesitaApariencias) {
      formulario.set(NEED_APPEARANCES, PDFBool.True);
    }
    this.salida.catalog.set(ACROFORM, contexto.register(formulario));
  }

  private nombreLibre(
    nombre: string,
    propios: ReadonlySet<string>,
    elegidos: readonly string[],
  ): string {
    if (!this.nombres.has(nombre)) {
      return nombre;
    }
    const ocupado = (candidato: string) =>
      this.nombres.has(candidato) ||
      propios.has(candidato) ||
      elegidos.includes(candidato);
    let numero = 2;
    while (ocupado(`${nombre}_${numero}`)) {
      numero += 1;
    }
    return `${nombre}_${numero}`;
  }

  /** Copia las fuentes del `/DR` del original; si dos se llaman igual, gana la primera. */
  private sumarFuentes(origen: PDFDocument, recursos: unknown): void {
    if (!(recursos instanceof PDFDict)) {
      return;
    }
    const fuentes = recursos.lookup(FONT);
    if (!(fuentes instanceof PDFDict)) {
      return;
    }
    const copiador = PDFObjectCopier.for(origen.context, this.salida.context);
    for (const [nombre, fuente] of fuentes.entries()) {
      const clave = nombre.decodeText();
      if (!this.fuentes.has(clave)) {
        this.fuentes.set(clave, copiador.copy(fuente));
      }
    }
  }
}

/** Los campos de los que cuelgan los widgets de las páginas, sin repetir y en orden. */
function camposRaiz(paginas: readonly PDFPage[]): PDFRef[] {
  const raices = new Set<PDFRef>();
  for (const pagina of paginas) {
    const anotaciones = pagina.node.lookup(ANNOTS);
    if (!(anotaciones instanceof PDFArray)) {
      continue;
    }
    for (let indice = 0; indice < anotaciones.size(); indice++) {
      const entrada = anotaciones.get(indice);
      const widget = anotaciones.lookup(indice);
      if (
        entrada instanceof PDFRef &&
        widget instanceof PDFDict &&
        widget.lookup(SUBTYPE) === WIDGET
      ) {
        const raiz = subirHastaLaRaiz(pagina.doc, entrada);
        if (raiz !== undefined) {
          raices.add(raiz);
        }
      }
    }
  }
  return [...raices];
}

function subirHastaLaRaiz(
  documento: PDFDocument,
  desde: PDFRef,
): PDFRef | undefined {
  let actual = desde;
  for (let nivel = 0; nivel < NIVELES_MAXIMOS; nivel++) {
    const nodo = documento.context.lookup(actual);
    const padre = nodo instanceof PDFDict ? nodo.get(PARENT) : undefined;
    if (!(padre instanceof PDFRef)) {
      return actual;
    }
    actual = padre;
  }
  return undefined;
}

function textoDe(valor: unknown): string | undefined {
  return valor instanceof PDFString || valor instanceof PDFHexString
    ? valor.decodeText()
    : undefined;
}
