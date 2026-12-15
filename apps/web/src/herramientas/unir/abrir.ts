import {
  type PDFContext,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNull,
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
 *   de `%PDF-`, tabla de objetos imposible…), si su `/Encrypt` apunta a algo
 *   que no es un diccionario (un número, una lista, un stream) o si está
 *   incompleto o usa una versión, revisión, longitud o método que no existe:
 *   el consejo de la contraseña no serviría, y el de guardarlo de nuevo, quizá
 *   sí.
 * - `pdf-protegido` si está cifrado de cualquier otra forma: con contraseña
 *   para abrirlo, solo con contraseña de propietario (restricciones de
 *   imprimir, copiar o editar, que cualquier lector abre sin pedir nada) o con
 *   otro manejador (por ejemplo, con certificado). No se intenta descifrar:
 *   quitar las restricciones tiene que ser un paso que elija el usuario, no un
 *   efecto de unir, y así unir hace lo mismo que el servidor (ver las
 *   decisiones 0004 y 0007).
 * - `sin-memoria` si el navegador no tiene memoria para leerlo.
 *
 * Protegido y dañado se distinguen por la estructura, no por el mensaje del
 * error de la biblioteca: si la lectura sin descifrar falla o el `/Encrypt`
 * no está bien hecho, está dañado; si todo eso está bien y está cifrado, está
 * protegido.
 */
export async function abrirPdf(bytes: ArrayBuffer): Promise<PDFDocument> {
  let documento: PDFDocument;
  try {
    documento = await PDFDocument.load(bytes, {
      ignoreEncryption: true,
      updateMetadata: false,
    });
  } catch (error) {
    throw falloAlLeer(error);
  }
  const { context } = documento;
  const cifrado = clasificarArchivo(context, new Uint8Array(bytes));
  if (cifrado === undefined) {
    delete context.trailerInfo.Encrypt;
    return documento;
  }
  throw new FalloUnion(cifrado);
}

const ENCRYPT = PDFName.of("Encrypt");
const ROOT = PDFName.of("Root");
const TYPE = PDFName.of("Type");
const XREF = PDFName.of("XRef");

/**
 * Si el PDF está cifrado y cómo, o `undefined` si no lo está.
 *
 * Está cifrado si cualquiera de estas vistas ve un `/Encrypt`:
 * - el trailer que ha leído pdf-lib (junta todos los trailers y se queda con
 *   el último `/Encrypt` que encuentra);
 * - el trailer al que apunta el último `startxref`, si se encuentra y tiene
 *   `/Root` (`trailerVigente`), que es el que miran pdf.js y qpdf;
 * - si ninguno de los dos trae `/Encrypt`, algún objeto con forma de
 *   diccionario de cifrado (`formaDeCifrado`): pdf-lib puede no ver el
 *   trailer (un xref stream que no sabe leer, un PDF sin tabla ni trailer que
 *   recupera buscando objetos) y aun así un lector puede ver el cifrado.
 *
 * Una vista nunca sirve para dar por no cifrado lo que otra ve cifrado: un PDF
 * al que una revisión posterior le quita el cifrado se rechaza, aunque pdf.js
 * y qpdf lo lean en claro. Es raro y rechazar de más es seguro; lo contrario
 * daría páginas ilegibles.
 *
 * Un `/Encrypt` que no existe (`/Encrypt 99 0 R` sin objeto 99) o `null` no
 * cuenta. Uno que existe y no es un diccionario es `pdf-danado`, como en el
 * servidor. Si hay varios, basta con que uno esté mal hecho para que sea
 * `pdf-danado`; si no, `pdf-protegido`.
 */
function clasificarArchivo(
  context: PDFContext,
  datos: Uint8Array,
): "pdf-protegido" | "pdf-danado" | undefined {
  const vistos = new Set<PDFObject>();
  const anadir = (valor: PDFObject | undefined) => {
    const objeto = context.lookup(valor);
    if (objeto !== undefined && objeto !== PDFNull) {
      vistos.add(objeto);
    }
  };
  anadir(context.trailerInfo.Encrypt);
  anadir(trailerVigente(context, datos)?.get(ENCRYPT));
  if (vistos.size === 0) {
    anadir(formaDeCifrado(context));
  }
  if (vistos.size === 0) {
    return undefined;
  }
  for (const encrypt of vistos) {
    if (
      !(encrypt instanceof PDFDict) ||
      clasificarCifrado(encrypt) === "pdf-danado"
    ) {
      return "pdf-danado";
    }
  }
  return "pdf-protegido";
}

/**
 * El primer objeto suelto con forma de diccionario de cifrado (`/Filter` con
 * un nombre, `/O` y `/U`), si hay alguno. Los streams no cuentan: su `/Filter`
 * es el de compresión.
 */
function formaDeCifrado(context: PDFContext): PDFDict | undefined {
  for (const [, objeto] of context.enumerateIndirectObjects()) {
    if (
      objeto instanceof PDFDict &&
      objeto.has(O) &&
      objeto.has(U) &&
      objeto.lookup(FILTER) instanceof PDFName
    ) {
      return objeto;
    }
  }
  return undefined;
}

const STARTXREF = palabra("startxref");
const XREF_TABLA = palabra("xref");
const TRAILER = palabra("trailer");
const CABECERA_OBJETO = /^\d+\s+\d+\s+obj/;
/** Lo que ocupa como mucho la cabecera `N G obj` de un objeto. */
const LARGO_CABECERA = 48;

/**
 * El trailer (o el diccionario del stream `/XRef`) al que apunta el último
 * `startxref`, si se encuentra y tiene `/Root`. Si algo no cuadra (por
 * ejemplo, desplazamientos mal, como en muchos PDF reparados, o el trailer
 * final de un linealizado, que solo trae `/Size`), `undefined`.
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
 * Si el `/Encrypt` está bien hecho (`pdf-protegido`) o no (`pdf-danado`).
 * Cada entrada se lee siguiendo las referencias (un `/O 8 0 R` vale), como
 * qpdf. Si algo falta o no existe en la especificación, el archivo está
 * dañado: un lector tampoco suele abrirlo, y el consejo de quitarle la
 * contraseña no serviría.
 */
function clasificarCifrado(encrypt: PDFDict): "pdf-protegido" | "pdf-danado" {
  const filtro = encrypt.lookup(FILTER);
  if (!(filtro instanceof PDFName)) {
    return "pdf-danado";
  }
  if (filtro !== STANDARD) {
    // Otro manejador: con certificado (`/Adobe.PubSec`) o de un programa.
    return "pdf-protegido";
  }
  const version = entero(encrypt.lookup(V));
  const revision = entero(encrypt.lookup(R));
  const aes256 = version === 5;
  const conocida =
    version !== undefined &&
    revision !== undefined &&
    [1, 2, 4, 5].includes(version) &&
    (aes256
      ? revision === 5 || revision === 6
      : revision >= 2 && revision <= 4);
  const largo = aes256 ? 48 : 32;
  const longitud = encrypt.lookup(LENGTH);
  const bits = entero(longitud);
  const completo =
    cadena(encrypt.lookup(O), largo) &&
    cadena(encrypt.lookup(U), largo) &&
    entero(encrypt.lookup(P)) !== undefined &&
    (!aes256 ||
      (cadena(encrypt.lookup(OE), 32) &&
        cadena(encrypt.lookup(UE), 32) &&
        cadena(encrypt.lookup(PERMS), 16))) &&
    (longitud === undefined ||
      (bits !== undefined &&
        bits >= 40 &&
        bits % 8 === 0 &&
        bits <= (aes256 ? 256 : 128)));
  if (!conocida || !completo) {
    return "pdf-danado";
  }
  if (
    version >= 4 &&
    (!filtroValido(encrypt, encrypt.lookup(STMF) ?? IDENTITY) ||
      !filtroValido(encrypt, encrypt.lookup(STRF) ?? IDENTITY))
  ) {
    return "pdf-danado";
  }
  return "pdf-protegido";
}

/**
 * Si un filtro de `/StmF` o `/StrF` existe en la especificación. Como la
 * biblioteca y pdf.js, un filtro que no está en `/CF` o sin `/CFM` no cifra, y
 * vale.
 */
function filtroValido(encrypt: PDFDict, nombre: PDFObject): boolean {
  if (!(nombre instanceof PDFName)) {
    return false;
  }
  if (nombre === IDENTITY) {
    return true;
  }
  const filtros = encrypt.lookup(CF);
  if (!(filtros instanceof PDFDict)) {
    return false;
  }
  const definicion = filtros.lookup(nombre);
  if (definicion === undefined) {
    return true;
  }
  if (!(definicion instanceof PDFDict)) {
    return false;
  }
  const forma = definicion.lookup(CFM);
  if (forma === undefined) {
    return true;
  }
  return forma instanceof PDFName && METODOS.has(forma.decodeText());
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

/** Lo que falla al leer sin descifrar: dañado, salvo que falte memoria. */
function falloAlLeer(error: unknown): FalloUnion {
  return new FalloUnion(
    esFaltaDeMemoria(error) ? "sin-memoria" : "pdf-danado",
    {
      cause: error,
    },
  );
}
