import {
  PDFArray,
  type PDFContext,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNumber,
  type PDFObject,
  PDFObjectParser,
  PDFStream,
  PDFString,
} from "@cantoo/pdf-lib";
import { esFaltaDeMemoria } from "../memoria";
import { FalloUnion } from "./fallo";

/**
 * Abre un PDF para unirlo, o falla con un código que dice por qué:
 * - `pdf-danado` si no se puede leer su estructura (cortado, basura detrás
 *   de `%PDF-`, tabla de objetos imposible…) o si su `/Encrypt` está
 *   incompleto o usa una versión o revisión que no existe: el consejo de la
 *   contraseña no serviría, y el de guardarlo de nuevo, quizá sí.
 * - Si está cifrado con el manejador estándar, se abre con la contraseña
 *   vacía: así se abren los que solo tienen contraseña de propietario
 *   (restricciones de imprimir o copiar), que cualquier lector abre sin pedir
 *   nada. El resultado sale sin cifrar (ver la decisión 0004).
 * - `pdf-protegido` si está cifrado y la contraseña vacía no lo abre (pide
 *   contraseña para abrirse), si usa otro manejador (por ejemplo, con
 *   certificado) o si cifra los streams y las cadenas de forma distinta, que
 *   la biblioteca descifraría mal sin avisar. En todos, hay que quitárselo.
 * - `sin-memoria` si el navegador no tiene memoria para leerlo.
 *
 * Protegido y dañado se distinguen por la estructura, no por el mensaje del
 * error de la biblioteca: si la primera lectura (sin descifrar) falla o el
 * `/Encrypt` no está completo, está dañado; si todo eso está bien y descifrar
 * falla, está protegido.
 */
export async function abrirPdf(bytes: ArrayBuffer): Promise<PDFDocument> {
  const lectura = await leerSinDescifrar(bytes);
  // Si está cifrado, la primera lectura ya no se guarda: no se tienen las dos
  // a la vez en memoria.
  if (lectura instanceof PDFDocument) {
    return lectura;
  }
  if (lectura.tipo !== "estandar") {
    throw new FalloUnion(lectura.tipo);
  }
  let descifrado: PDFDocument;
  try {
    descifrado = await PDFDocument.load(
      lectura.conId ? bytes : conIdVacio(bytes),
      { password: "", updateMetadata: false },
    );
  } catch (error) {
    // Sin `/ID` (la especificación lo exige), si ni así se abre, está mal
    // hecho: guardarlo de nuevo le pone uno.
    throw falloAlAbrir(error, lectura.conId ? "pdf-protegido" : "pdf-danado");
  }
  // Al descifrarlo, la biblioteca le quita `/Encrypt`. Si siguiera ahí, sus
  // páginas saldrían ilegibles: mejor fallar.
  if (descifrado.isEncrypted) {
    throw new FalloUnion("pdf-protegido");
  }
  return descifrado;
}

/** Qué hacer con un PDF cifrado, según su `/Encrypt`. */
type Cifrado =
  | {
      readonly tipo: "estandar";
      /** Si el trailer trae un `/ID` que la biblioteca sepa usar. */
      readonly conId: boolean;
    }
  | { readonly tipo: "pdf-protegido" | "pdf-danado" };

/**
 * Lee sin descifrar. Si no está cifrado, ya es el documento: los PDF normales
 * se leen una sola vez. Si lo está, solo devuelve cómo, y la lectura se suelta.
 */
async function leerSinDescifrar(
  bytes: ArrayBuffer,
): Promise<PDFDocument | Cifrado> {
  let documento: PDFDocument;
  try {
    documento = await PDFDocument.load(bytes, {
      ignoreEncryption: true,
      updateMetadata: false,
    });
  } catch (error) {
    throw falloAlAbrir(error, "pdf-danado");
  }
  const { context } = documento;
  const encrypt = diccionarioDeCifrado(context, new Uint8Array(bytes));
  if (encrypt === undefined) {
    delete context.trailerInfo.Encrypt;
    return documento;
  }
  return encrypt === "distinto"
    ? { tipo: "pdf-danado" }
    : clasificarCifrado(encrypt, context);
}

const ENCRYPT = PDFName.of("Encrypt");
const ROOT = PDFName.of("Root");
const TYPE = PDFName.of("Type");
const XREF = PDFName.of("XRef");

/**
 * El `/Encrypt` que vale, como lo ve pdf.js: el del trailer al que apunta el
 * último `startxref`, que es la revisión más reciente.
 *
 * pdf-lib lee los trailers en orden y se queda con el último `/Encrypt` que
 * encuentra, aunque una revisión posterior lo haya quitado: entonces
 * «descifraría» objetos que ya están en claro y saldría basura. Por eso, si
 * ese trailer está completo (tiene `/Root`) y no trae `/Encrypt`, el PDF no
 * está cifrado. Si no se encuentra (desplazamientos mal, como en muchos PDF
 * reparados) o no está completo (el trailer final de un PDF linealizado solo
 * trae `/Size`), vale lo que ha leído pdf-lib.
 *
 * Devuelve `undefined` si no está cifrado: tampoco cuenta un `/Encrypt` que
 * no es un diccionario (`/Encrypt 5`, `/Encrypt []`), que no cifra nada.
 * Devuelve `"distinto"` si los dos trailers apuntan a diccionarios distintos.
 */
function diccionarioDeCifrado(
  context: PDFContext,
  datos: Uint8Array,
): PDFDict | "distinto" | undefined {
  const leido = context.lookup(context.trailerInfo.Encrypt);
  if (!(leido instanceof PDFDict)) {
    return undefined;
  }
  const vigente = trailerVigente(context, datos);
  if (vigente === undefined) {
    return leido;
  }
  const propio = context.lookup(vigente.get(ENCRYPT));
  if (!(propio instanceof PDFDict)) {
    return undefined;
  }
  return propio === leido ? leido : "distinto";
}

const STARTXREF = palabra("startxref");
const XREF_TABLA = palabra("xref");
const TRAILER = palabra("trailer");
const CABECERA_OBJETO = /^\d+\s+\d+\s+obj/;
/** Lo que ocupa como mucho la cabecera `N G obj` de un objeto. */
const LARGO_CABECERA = 48;

/**
 * El trailer (o el diccionario del stream `/XRef`) al que apunta el último
 * `startxref`, si se encuentra y tiene `/Root`. Si algo no cuadra, `undefined`.
 */
function trailerVigente(
  context: PDFContext,
  datos: Uint8Array,
): PDFDict | undefined {
  const inicio = ultimaPosicion(datos, STARTXREF);
  if (inicio < 0) {
    return undefined;
  }
  let posicion = saltarBlancos(datos, inicio + STARTXREF.length);
  let desplazamiento = 0;
  let cifras = 0;
  while (esCifra(datos[posicion]) && cifras < 12) {
    desplazamiento = desplazamiento * 10 + (datos[posicion] - 0x30);
    posicion += 1;
    cifras += 1;
  }
  if (cifras === 0 || desplazamiento >= datos.length) {
    return undefined;
  }
  const destino = saltarBlancos(datos, desplazamiento);
  let trailer: PDFObject | undefined;
  try {
    if (empiezaPor(datos, destino, XREF_TABLA)) {
      // Entre `xref` y `trailer` solo hay entradas de la tabla.
      const palabraTrailer = posicionDesde(datos, TRAILER, destino);
      if (palabraTrailer < 0) {
        return undefined;
      }
      trailer = leerObjeto(
        context,
        datos.subarray(palabraTrailer + TRAILER.length),
      );
    } else {
      const cabecera = CABECERA_OBJETO.exec(
        String.fromCharCode(
          ...datos.subarray(destino, destino + LARGO_CABECERA),
        ),
      );
      if (cabecera === null) {
        return undefined;
      }
      const objeto = leerObjeto(
        context,
        datos.subarray(destino + cabecera[0].length),
      );
      trailer =
        objeto instanceof PDFStream && objeto.dict.get(TYPE) === XREF
          ? objeto.dict
          : undefined;
    }
  } catch {
    return undefined;
  }
  return trailer instanceof PDFDict && trailer.has(ROOT) ? trailer : undefined;
}

function leerObjeto(context: PDFContext, datos: Uint8Array): PDFObject {
  return PDFObjectParser.forBytes(datos, context).parseObject();
}

const FILTER = PDFName.of("Filter");
const STANDARD = PDFName.of("Standard");
const IDENTITY = PDFName.of("Identity");
const V = PDFName.of("V");
const R = PDFName.of("R");
const O = PDFName.of("O");
const U = PDFName.of("U");
const P = PDFName.of("P");
const OE = PDFName.of("OE");
const UE = PDFName.of("UE");
const PERMS = PDFName.of("Perms");
const LENGTH = PDFName.of("Length");
const CF = PDFName.of("CF");
const CFM = PDFName.of("CFM");
const STMF = PDFName.of("StmF");
const STRF = PDFName.of("StrF");
const METODOS = new Set(["None", "V2", "AESV2", "AESV3"]);

/**
 * Comprueba que el `/Encrypt` tiene lo que la biblioteca necesita para
 * descifrarlo bien, con los mismos accesos que ella (`get`, sin seguir
 * referencias, salvo en los filtros). Si algo falta o no existe en la
 * especificación, el archivo está dañado: si se intentara igual, el fallo se
 * confundiría con «pide contraseña».
 */
function clasificarCifrado(encrypt: PDFDict, context: PDFContext): Cifrado {
  const filtro = encrypt.get(FILTER);
  if (!(filtro instanceof PDFName)) {
    return { tipo: "pdf-danado" };
  }
  if (filtro !== STANDARD) {
    // Otro manejador: con certificado (`/Adobe.PubSec`) o de un programa.
    return { tipo: "pdf-protegido" };
  }
  const version = entero(encrypt.get(V));
  const revision = entero(encrypt.get(R));
  const aes256 = version === 5;
  const conocida =
    version !== undefined &&
    revision !== undefined &&
    [1, 2, 4, 5].includes(version) &&
    (aes256
      ? revision === 5 || revision === 6
      : revision >= 2 && revision <= 4);
  const largo = aes256 ? 48 : 32;
  const longitud = encrypt.get(LENGTH);
  const bits = entero(longitud);
  const completo =
    cadena(encrypt.get(O), largo) &&
    cadena(encrypt.get(U), largo) &&
    entero(encrypt.get(P)) !== undefined &&
    (!aes256 ||
      (cadena(encrypt.get(OE), 32) &&
        cadena(encrypt.get(UE), 32) &&
        cadena(encrypt.get(PERMS), 16))) &&
    (longitud === undefined ||
      (bits !== undefined &&
        bits >= 40 &&
        bits % 8 === 0 &&
        bits <= (aes256 ? 256 : 128)));
  if (!conocida || !completo) {
    return { tipo: "pdf-danado" };
  }
  if (version >= 4) {
    const streams = metodo(encrypt, encrypt.lookup(STMF) ?? IDENTITY);
    const cadenas = metodo(encrypt, encrypt.lookup(STRF) ?? IDENTITY);
    if (streams === undefined || cadenas === undefined) {
      return { tipo: "pdf-danado" };
    }
    // pdf-lib descifra los streams con el filtro de las cadenas: con dos
    // filtros distintos, las páginas saldrían en blanco sin avisar.
    if (streams !== cadenas) {
      return { tipo: "pdf-protegido" };
    }
  }
  return { tipo: "estandar", conId: tieneId(context) };
}

/**
 * Cómo cifra un filtro de `/CF`, o `undefined` si no se puede saber. Como la
 * biblioteca y pdf.js, un filtro que no está en `/CF` o sin `/CFM` no cifra.
 */
function metodo(encrypt: PDFDict, nombre: PDFObject): string | undefined {
  if (!(nombre instanceof PDFName)) {
    return undefined;
  }
  if (nombre === IDENTITY) {
    return "None";
  }
  const filtros = encrypt.lookup(CF);
  if (!(filtros instanceof PDFDict)) {
    return undefined;
  }
  const definicion = filtros.lookup(nombre);
  if (definicion === undefined) {
    return "None";
  }
  if (!(definicion instanceof PDFDict)) {
    return undefined;
  }
  const forma = definicion.lookup(CFM);
  if (forma === undefined) {
    return "None";
  }
  const valor = forma instanceof PDFName ? forma.decodeText() : undefined;
  return valor !== undefined && METODOS.has(valor) ? valor : undefined;
}

/** La biblioteca usa el primer elemento de `/ID`, y falla si no es una cadena. */
function tieneId(context: PDFContext): boolean {
  const id = context.lookup(context.trailerInfo.ID);
  return id instanceof PDFArray && cadena(id.get(0), 0);
}

/**
 * Los bytes con un trailer más al final que solo trae `/ID [<> <>]`: pdf-lib
 * se queda con el último `/ID` que lee y calcula la clave con uno vacío, como
 * pdf.js. Si no es la clave buena, la comprobación de la contraseña vacía
 * falla y no se abre: nunca sale basura. Copia los bytes, pero solo en estos
 * archivos, que son raros.
 */
function conIdVacio(bytes: ArrayBuffer): Uint8Array {
  const extra = palabra("\ntrailer\n<< /ID [<> <>] >>\n");
  const salida = new Uint8Array(bytes.byteLength + extra.length);
  salida.set(new Uint8Array(bytes));
  salida.set(extra, bytes.byteLength);
  return salida;
}

function entero(objeto: PDFObject | undefined): number | undefined {
  if (!(objeto instanceof PDFNumber)) {
    return undefined;
  }
  const valor = objeto.asNumber();
  return Number.isInteger(valor) ? valor : undefined;
}

function cadena(objeto: PDFObject | undefined, minimo: number): boolean {
  return (
    (objeto instanceof PDFString || objeto instanceof PDFHexString) &&
    objeto.asBytes().length >= minimo
  );
}

// --- Búsqueda en los bytes -------------------------------------------------

function palabra(texto: string): Uint8Array {
  return Uint8Array.from(texto, (caracter) => caracter.charCodeAt(0));
}

function esCifra(byte: number | undefined): boolean {
  return byte !== undefined && byte >= 0x30 && byte <= 0x39;
}

/** Espacio, tabulador, salto de línea, retorno, salto de página y nulo. */
function esBlanco(byte: number | undefined): boolean {
  return (
    byte === 0x20 ||
    byte === 0x09 ||
    byte === 0x0a ||
    byte === 0x0d ||
    byte === 0x0c ||
    byte === 0x00
  );
}

function saltarBlancos(datos: Uint8Array, desde: number): number {
  let posicion = desde;
  while (esBlanco(datos[posicion])) {
    posicion += 1;
  }
  return posicion;
}

function empiezaPor(
  datos: Uint8Array,
  posicion: number,
  buscada: Uint8Array,
): boolean {
  for (let i = 0; i < buscada.length; i++) {
    if (datos[posicion + i] !== buscada[i]) {
      return false;
    }
  }
  return true;
}

function posicionDesde(
  datos: Uint8Array,
  buscada: Uint8Array,
  desde: number,
): number {
  for (let i = desde; i + buscada.length <= datos.length; i++) {
    if (empiezaPor(datos, i, buscada)) {
      return i;
    }
  }
  return -1;
}

function ultimaPosicion(datos: Uint8Array, buscada: Uint8Array): number {
  for (let i = datos.length - buscada.length; i >= 0; i--) {
    if (empiezaPor(datos, i, buscada)) {
      return i;
    }
  }
  return -1;
}

function falloAlAbrir(
  error: unknown,
  codigo: "pdf-danado" | "pdf-protegido",
): FalloUnion {
  return new FalloUnion(esFaltaDeMemoria(error) ? "sin-memoria" : codigo, {
    cause: error,
  });
}
