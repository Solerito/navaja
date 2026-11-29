import {
  PDFArray,
  PDFDict,
  type PDFDocument,
  PDFName,
  PDFNumber,
  type PDFObject,
  PDFRef,
} from "@cantoo/pdf-lib";

const PERMS = PDFName.of("Perms");
const DOC_MDP = PDFName.of("DocMDP");
const UR3 = PDFName.of("UR3");
const ACROFORM = PDFName.of("AcroForm");
const SIG_FLAGS = PDFName.of("SigFlags");
const FIELDS = PDFName.of("Fields");
const KIDS = PDFName.of("Kids");
const FT = PDFName.of("FT");
const V = PDFName.of("V");
const SIG = PDFName.of("Sig");
/** Bit 2 de `SigFlags` (AppendOnly). */
const APPEND_ONLY = 2;
/** Como `MAXIMO_CAMPOS` en la API: un formulario más grande se da por firmado. */
export const MAXIMO_CAMPOS = 100_000;

/**
 * Si el PDF tiene una firma digital que deja de valer al unirlo. Mismo criterio
 * que `tiene_firma` en la API (`comprimir/herramienta.py`): un `/Perms` en el
 * catálogo con `/DocMDP` o `/UR3`, el bit AppendOnly de `SigFlags` o un campo
 * de tipo `/Sig` (también heredado del padre) con valor (`/V`). Un campo de
 * firma vacío no cuenta, ni el bit SignaturesExist solo.
 *
 * Recorre los campos sin recursión, sin repetir nodos (puede haber ciclos en
 * `/Kids`) y con tope: si no caben, se da por firmado, porque es mejor un aviso
 * de más que perder una firma sin decirlo. Si el formulario está tan roto que
 * no se puede recorrer, no se avisa.
 */
export function tieneFirma(documento: PDFDocument): boolean {
  try {
    return buscarFirma(documento);
  } catch {
    return false;
  }
}

function buscarFirma(documento: PDFDocument): boolean {
  const { catalog, context } = documento;
  const permisos = catalog.lookup(PERMS);
  if (
    permisos instanceof PDFDict &&
    (permisos.has(DOC_MDP) || permisos.has(UR3))
  ) {
    return true;
  }
  const formulario = catalog.lookup(ACROFORM);
  if (!(formulario instanceof PDFDict)) {
    return false;
  }
  const banderas = formulario.lookup(SIG_FLAGS);
  if (
    banderas instanceof PDFNumber &&
    Math.trunc(banderas.asNumber()) & APPEND_ONLY
  ) {
    return true;
  }
  const campos = formulario.lookup(FIELDS);
  if (!(campos instanceof PDFArray)) {
    return false;
  }

  const pendientes: [PDFObject | undefined, PDFObject | undefined][] = [];
  let metidos = 0;
  /** Mete los hijos; `false` si con ellos se pasa del tope. */
  const meter = (hijos: PDFArray, tipo: PDFObject | undefined): boolean => {
    metidos += hijos.size();
    if (metidos > MAXIMO_CAMPOS) {
      return false;
    }
    for (let indice = 0; indice < hijos.size(); indice++) {
      pendientes.push([hijos.get(indice), tipo]);
    }
    return true;
  };

  if (!meter(campos, undefined)) {
    return true;
  }
  const vistos = new Set<PDFRef>();
  for (
    let siguiente = pendientes.pop();
    siguiente !== undefined;
    siguiente = pendientes.pop()
  ) {
    const [entrada, tipoHeredado] = siguiente;
    if (entrada instanceof PDFRef) {
      if (vistos.has(entrada)) {
        continue;
      }
      vistos.add(entrada);
    }
    const campo = entrada instanceof PDFRef ? context.lookup(entrada) : entrada;
    if (!(campo instanceof PDFDict)) {
      continue;
    }
    const tipo = campo.lookup(FT) ?? tipoHeredado;
    if (tipo === SIG && campo.has(V)) {
      return true;
    }
    const hijos = campo.lookup(KIDS);
    if (hijos instanceof PDFArray && !meter(hijos, tipo)) {
      return true;
    }
  }
  return false;
}
