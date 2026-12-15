/**
 * Intentos de romper los errores de unir (tarea 08) con PDF raros escritos a
 * mano en la propia prueba (nunca documentos reales): cifrados hechos a mano
 * con `/Encrypt` incompleto o raro (dañado frente a protegido: todo cifrado
 * bien hecho es protegido), cifrado en revisiones incrementales,
 * objetos que se quedan sin cifrar, basura detrás de un PDF válido y fallos
 * en una página concreta. pdf.js, un lector distinto del que une, hace de
 * árbitro: si él ve unas páginas, el resultado debe enseñar esas mismas.
 */
import { createHash } from "node:crypto";
import { PDFDocument } from "@cantoo/pdf-lib";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import {
  type CodigoError,
  ErrorHerramienta,
  ejecutarHerramienta,
} from "../contrato";
import { unir } from ".";
import { atenderPeticion, type RespuestaUnion } from "./protocolo";

beforeAll(async () => {
  // La primera carga de pdf.js tarda: que no cuente en la primera prueba.
  await import("pdfjs-dist/legacy/build/pdf.mjs");
}, 120_000);

// --- Bytes ---------------------------------------------------------------------

/** Todo es latin1: un carácter es un byte y los offsets cuadran. */
function bytes(texto: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(texto, (caracter) => caracter.charCodeAt(0));
}

/** Latin1 de verdad (no windows-1252, como haría `TextDecoder`). */
function latin1(datos: Uint8Array): string {
  return Buffer.from(datos).toString("latin1");
}

function hex(datos: Uint8Array): string {
  return `<${Buffer.from(datos).toString("hex")}>`;
}

function juntar(...partes: (Uint8Array | readonly number[])[]): Uint8Array {
  return Uint8Array.from(partes.flatMap((parte) => [...parte]));
}

// --- Construcción de PDF a mano ---------------------------------------------

type Objeto = string | { readonly dict: string; readonly datos: string };

function cuerpo(numero: number, objeto: Objeto): string {
  const contenido =
    typeof objeto === "string"
      ? objeto
      : `<< ${objeto.dict} /Length ${objeto.datos.length} >>\nstream\n${objeto.datos}\nendstream`;
  return `${numero} 0 obj\n${contenido}\nendobj\n`;
}

const FUENTE = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>";

function contenido(marca: string): Objeto {
  return { dict: "", datos: `BT /F1 18 Tf 20 20 Td (${marca}) Tj ET` };
}

const PAGINA_NORMAL =
  "/MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >>";

/**
 * 1 catálogo, 2 árbol de páginas, 3 fuente y una página con su contenido por
 * cada marca (4 y 5, 6 y 7…).
 */
function objetosDocumento(marcas: readonly string[]): Objeto[] {
  const hijos = marcas.map((_, i) => `${4 + 2 * i} 0 R`).join(" ");
  const objetos: Objeto[] = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Kids [${hijos}] /Count ${marcas.length} >>`,
    FUENTE,
  ];
  marcas.forEach((marca, i) => {
    objetos.push(
      `<< /Type /Page /Parent 2 0 R ${PAGINA_NORMAL} /Contents ${5 + 2 * i} 0 R >>`,
      contenido(marca),
    );
  });
  return objetos;
}

/** PDF 1.4 con tabla xref clásica y entradas extra en el trailer. */
function pdfClasico(
  objetos: readonly Objeto[],
  trailer = "",
): Uint8Array<ArrayBuffer> {
  let texto = "%PDF-1.4\n%\xe2\xe3\xcf\xd3\n";
  const offsets: number[] = [];
  objetos.forEach((objeto, i) => {
    offsets.push(texto.length);
    texto += cuerpo(i + 1, objeto);
  });
  const inicioXref = texto.length;
  texto += `xref\n0 ${objetos.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) {
    texto += `${String(offset).padStart(10, "0")} 00000 n \n`;
  }
  texto += `trailer\n<< /Size ${objetos.length + 1} /Root 1 0 R ${trailer} >>\n`;
  texto += `startxref\n${inicioXref}\n%%EOF\n`;
  return bytes(texto);
}

/**
 * Revisión incremental: los objetos nuevos o cambiados van al final con su
 * sección xref y un trailer con `/Prev` y las entradas extra que se pidan.
 */
function anadirRevision(
  base: Uint8Array,
  cambios: ReadonlyMap<number, Objeto>,
  trailer = "",
): Uint8Array<ArrayBuffer> {
  let texto = latin1(base);
  const previo = Number(/startxref\s+(\d+)\s+%%EOF\s*$/.exec(texto)?.[1]);
  const tamano = Number(/\/Size (\d+)/.exec(texto)?.[1]);
  const offsets = new Map<number, number>();
  for (const [numero, objeto] of cambios) {
    offsets.set(numero, texto.length);
    texto += cuerpo(numero, objeto);
  }
  const inicioXref = texto.length;
  texto += "xref\n0 1\n0000000000 65535 f \n";
  for (const [numero, offset] of offsets) {
    texto += `${numero} 1\n${String(offset).padStart(10, "0")} 00000 n \n`;
  }
  const nuevoTamano = Math.max(tamano, ...cambios.keys()) + 1;
  texto += `trailer\n<< /Size ${nuevoTamano} /Root 1 0 R /Prev ${previo} ${trailer} >>\n`;
  texto += `startxref\n${inicioXref}\n%%EOF\n`;
  return bytes(texto);
}

// --- Cifrado estándar (RC4) escrito a mano ---------------------------------------
// Algoritmos 2, 3, 4 y 5 de la especificación (ISO 32000-1, 7.6.3): así se
// pueden fabricar diccionarios /Encrypt raros que ningún programa escribiría.

const RELLENO = Uint8Array.from([
  0x28, 0xbf, 0x4e, 0x5e, 0x4e, 0x75, 0x8a, 0x41, 0x64, 0x00, 0x4e, 0x56, 0xff,
  0xfa, 0x01, 0x08, 0x2e, 0x2e, 0x00, 0xb6, 0xd0, 0x68, 0x3e, 0x80, 0x2f, 0x0c,
  0xa9, 0xfe, 0x64, 0x53, 0x69, 0x7a,
]);

function md5(...partes: (Uint8Array | readonly number[])[]): Uint8Array {
  return new Uint8Array(
    createHash("md5")
      .update(juntar(...partes))
      .digest(),
  );
}

function rc4(clave: Uint8Array, datos: Uint8Array): Uint8Array {
  const s = Uint8Array.from({ length: 256 }, (_, i) => i);
  let j = 0;
  for (let i = 0; i < 256; i++) {
    j = (j + s[i] + clave[i % clave.length]) & 0xff;
    [s[i], s[j]] = [s[j], s[i]];
  }
  const salida = new Uint8Array(datos.length);
  let i = 0;
  j = 0;
  for (let k = 0; k < datos.length; k++) {
    i = (i + 1) & 0xff;
    j = (j + s[i]) & 0xff;
    [s[i], s[j]] = [s[j], s[i]];
    salida[k] = datos[k] ^ s[(s[i] + s[j]) & 0xff];
  }
  return salida;
}

function rellenar(contrasena: string): Uint8Array {
  const salida = new Uint8Array(32);
  const propia = bytes(contrasena).subarray(0, 32);
  salida.set(propia);
  salida.set(RELLENO.subarray(0, 32 - propia.length), propia.length);
  return salida;
}

interface Seguridad {
  /** Revisión del manejador estándar: 2 (40 bits), 3 o 4 (128 bits). */
  readonly R: 2 | 3 | 4;
  /** El primer elemento de `/ID`; vacío si el archivo no lleva `/ID`. */
  readonly id: Uint8Array;
  readonly encryptMetadata?: boolean;
}

const P = -3904;

/** Clave del archivo y entradas /O y /U, con contraseña de usuario vacía. */
function prepararCifrado({ R, id, encryptMetadata = true }: Seguridad) {
  const n = R === 2 ? 5 : 16;
  const vueltas = (clave: Uint8Array) => {
    let h = clave;
    if (R >= 3) {
      for (let i = 0; i < 50; i++) {
        h = md5(h.subarray(0, n));
      }
    }
    return h.subarray(0, n);
  };
  const conXor = (clave: Uint8Array, datos: Uint8Array) => {
    let salida = rc4(clave, datos);
    if (R >= 3) {
      for (let i = 1; i <= 19; i++) {
        salida = rc4(
          clave.map((byte) => byte ^ i),
          salida,
        );
      }
    }
    return salida;
  };
  const claveO = vueltas(md5(rellenar("propietario-de-prueba")));
  const O = conXor(claveO, rellenar(""));
  const permisos = new Uint8Array(4);
  new DataView(permisos.buffer).setInt32(0, P, true);
  const clave = vueltas(
    md5(
      rellenar(""),
      O,
      permisos,
      id,
      R >= 4 && !encryptMetadata ? [0xff, 0xff, 0xff, 0xff] : [],
    ),
  );
  const U =
    R === 2
      ? rc4(clave, RELLENO)
      : juntar(conXor(clave, md5(RELLENO, id)), new Uint8Array(16));
  /** Cifra los bytes de un objeto con la clave de ese objeto (algoritmo 1). */
  const cifrarObjeto = (numero: number, datos: string) =>
    latin1(
      rc4(
        md5(clave, [
          numero & 0xff,
          (numero >> 8) & 0xff,
          (numero >> 16) & 0xff,
          0,
          0,
        ]).subarray(0, Math.min(n + 5, 16)),
        bytes(datos),
      ),
    );
  return { O, U, cifrarObjeto };
}

/** El diccionario /Encrypt habitual para cada revisión. */
function diccionarioEncrypt(
  { R, encryptMetadata = true }: Seguridad,
  O: Uint8Array,
  U: Uint8Array,
  filtrosV4 = "/StmF /StdCF /StrF /StdCF",
): string {
  const comun = `/Filter /Standard /O ${hex(O)} /U ${hex(U)} /P ${P}`;
  if (R === 2) {
    return `<< ${comun} /V 1 /R 2 >>`;
  }
  if (R === 3) {
    return `<< ${comun} /V 2 /R 3 /Length 128 >>`;
  }
  return `<< ${comun} /V 4 /R 4 /Length 128 /CF << /StdCF << /CFM /V2 /Length 16 /AuthEvent /DocOpen >> >> ${filtrosV4}${encryptMetadata ? "" : " /EncryptMetadata false"} >>`;
}

const ID = Uint8Array.from({ length: 16 }, (_, i) => (i * 37 + 11) & 0xff);
const TRAILER_ID = `/ID [${hex(ID)} ${hex(ID)}]`;

interface OpcionesCifrado {
  readonly seguridad?: Seguridad;
  /** Cambia el diccionario /Encrypt que se escribe (no la clave con que se cifra). */
  readonly encrypt?: (normal: string) => string;
  /** Qué streams se cifran, por número de objeto (por defecto, todos). */
  readonly cifrar?: (numero: number) => boolean;
  /** Si el trailer lleva /ID. */
  readonly conId?: boolean;
}

/**
 * Un PDF cifrado solo con contraseña de propietario (se abre sin pedir nada),
 * con una página por marca. El /Encrypt va como objeto indirecto al final.
 */
function pdfCifradoAMano(
  marcas: readonly string[],
  {
    seguridad = { R: 3, id: ID },
    encrypt = (normal) => normal,
    cifrar = () => true,
    conId = true,
  }: OpcionesCifrado = {},
): Uint8Array<ArrayBuffer> {
  const { O, U, cifrarObjeto } = prepararCifrado(seguridad);
  const objetos = objetosDocumento(marcas).map((objeto, i) =>
    typeof objeto === "string" || !cifrar(i + 1)
      ? objeto
      : { dict: objeto.dict, datos: cifrarObjeto(i + 1, objeto.datos) },
  );
  objetos.push(encrypt(diccionarioEncrypt(seguridad, O, U)));
  return pdfClasico(
    objetos,
    `/Encrypt ${objetos.length} 0 R ${conId ? TRAILER_ID : ""}`,
  );
}

function archivo(datos: Uint8Array, nombre: string): File {
  return new File([datos as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

const BUENO_A = pdfClasico(objetosDocumento(["A1"]));
const BUENO_C = pdfClasico(objetosDocumento(["C1"]));

// --- Lectura con pdf.js ------------------------------------------------------

/** Texto de cada página según pdf.js; `null` si pdf.js no puede abrirlo. */
async function textosPdfjs(datos: Uint8Array | Blob): Promise<string[] | null> {
  const { getDocument } = await import("pdfjs-dist/legacy/build/pdf.mjs");
  const copia =
    datos instanceof Blob
      ? new Uint8Array(await datos.arrayBuffer())
      : datos.slice();
  const tarea = getDocument({ data: copia, verbosity: 0 });
  try {
    const documento = await tarea.promise;
    const textos: string[] = [];
    for (let numero = 1; numero <= documento.numPages; numero++) {
      const { items } = await (
        await documento.getPage(numero)
      ).getTextContent();
      textos.push(
        items
          .map((item) => ("str" in item ? item.str : ""))
          .join("")
          .trim(),
      );
    }
    return textos;
  } catch {
    return null;
  } finally {
    await tarea.destroy();
  }
}

type Desenlace =
  | { readonly textos: string[] }
  | { readonly codigo: CodigoError; readonly archivo: number | undefined };

/** Une los PDF (nombres «0.pdf», «1.pdf»…) y dice qué ha salido. */
async function unirYVer(...entradas: Uint8Array[]): Promise<Desenlace> {
  try {
    const { datos } = await ejecutarHerramienta(
      unir,
      entradas.map((datos, i) => archivo(datos, `${i}.pdf`)),
      {},
    );
    const textos = await textosPdfjs(datos);
    expect(textos, "pdf.js debe poder abrir el resultado").not.toBeNull();
    return { textos: textos ?? [] };
  } catch (error) {
    expect(error).toBeInstanceOf(ErrorHerramienta);
    const { codigo, archivo: posicion } = error as ErrorHerramienta;
    return { codigo, archivo: posicion };
  }
}

/**
 * Lo que debe pasar con un PDF cifrado bien hecho, aunque pdf.js lo abra sin
 * pedir nada: no se une y se señala ese archivo (ver la decisión 0007).
 */
async function seRechazaComoProtegido(cifrado: Uint8Array): Promise<void> {
  expect(await unirYVer(BUENO_A, cifrado, BUENO_C)).toEqual({
    codigo: "pdf-protegido",
    archivo: 1,
  });
}

/**
 * Lo que debe pasar con un PDF que pdf.js abre: se une y cada página
 * enseña lo mismo que en el original.
 */
async function seUneComoLoVePdfjs(raro: Uint8Array): Promise<void> {
  const vista = await textosPdfjs(raro);
  expect(vista, "pdf.js debe poder abrir el archivo de prueba").not.toBeNull();
  expect(await unirYVer(BUENO_A, raro, BUENO_C)).toEqual({
    textos: ["A1", ...(vista ?? []), "C1"],
  });
}

// --- Cifrados raros ---------------------------------------------------------------

describe("cifrados hechos a mano", () => {
  it.each([
    ["RC4 de 40 bits (R2)", { R: 2, id: ID }],
    ["RC4 de 128 bits (R3)", { R: 3, id: ID }],
    ["filtros de cifrado con RC4 (V4, R4)", { R: 4, id: ID }],
    [
      "V4 sin cifrar los metadatos (/EncryptMetadata false)",
      { R: 4, id: ID, encryptMetadata: false },
    ],
  ] satisfies [string, Seguridad][])(
    "%s, solo de propietario: pdf-protegido de ese archivo",
    async (_caso, seguridad) => {
      const cifrado = pdfCifradoAMano(["CIF-1", "CIF-2"], { seguridad });
      // El cifrado hecho a mano es de verdad: el texto no está en claro, y un
      // lector lo abre sin pedir nada.
      expect(latin1(cifrado)).not.toContain("CIF-1");
      expect(await textosPdfjs(cifrado)).toEqual(["CIF-1", "CIF-2"]);
      await seRechazaComoProtegido(cifrado);
    },
  );

  // Filtros válidos pero distintos para streams y cadenas: es un cifrado bien
  // hecho, así que protegido, no dañado (pdf.js lo lee bien).
  it.each([
    [
      "/StmF /Identity (streams en claro, cadenas cifradas)",
      (normal: string) => normal.replace("/StmF /StdCF", "/StmF /Identity"),
      false,
    ],
    [
      "/StrF /Identity (streams cifrados, cadenas en claro)",
      (normal: string) => normal.replace("/StrF /StdCF", "/StrF /Identity"),
      true,
    ],
  ])(
    "V4 con %s: pdf-protegido de ese archivo",
    async (_caso, encrypt, cifrarStreams) => {
      const raro = pdfCifradoAMano(["FILTROS-1"], {
        seguridad: { R: 4, id: ID },
        cifrar: () => cifrarStreams,
        encrypt,
      });
      expect(await textosPdfjs(raro)).toEqual(["FILTROS-1"]);
      await seRechazaComoProtegido(raro);
    },
  );

  // Un /Encrypt bien hecho cuenta como cifrado aunque su filtro no cifre nada,
  // como en qpdf (el servidor).
  it("V4 con un filtro /CFM /None (cifrado que no cifra): pdf-protegido", async () => {
    const nulo = pdfCifradoAMano(["NONE-1"], {
      seguridad: { R: 4, id: ID },
      cifrar: () => false,
      encrypt: (normal) => normal.replace("/CFM /V2", "/CFM /None"),
    });
    expect(await textosPdfjs(nulo)).toEqual(["NONE-1"]);
    await seRechazaComoProtegido(nulo);
  });

  it("el trailer apunta /Encrypt a un objeto que no existe: se trata como sin cifrar, como pdf.js", async () => {
    const huerfano = pdfClasico(
      objetosDocumento(["HUERFANO"]),
      `/Encrypt 99 0 R ${TRAILER_ID}`,
    );
    await seUneComoLoVePdfjs(huerfano);
  });

  it("un PDF sin cifrar con /Encrypt null (equivale a no tenerlo) se une", async () => {
    const conNull = pdfClasico(
      objetosDocumento(["ENCRYPT-NULL"]),
      `/Encrypt null ${TRAILER_ID}`,
    );
    await seUneComoLoVePdfjs(conNull);
  });

  // Un /Encrypt que existe pero no es un diccionario está mal hecho: pdf.js lo
  // abre como un PDF normal, pero el servidor (pikepdf) lo da por dañado, y
  // unir hace lo mismo.
  it.each([
    ["un número", "/Encrypt 5"],
    ["una lista", "/Encrypt []"],
  ])(
    "un PDF con /Encrypt %s: pdf-danado de ese archivo, como en el servidor",
    async (_caso, entrada) => {
      const raro = pdfClasico(
        objetosDocumento(["NO-CIFRADO"]),
        `${entrada} ${TRAILER_ID}`,
      );
      expect(await unirYVer(BUENO_A, raro, BUENO_C)).toEqual({
        codigo: "pdf-danado",
        archivo: 1,
      });
    },
  );

  // Las entradas del /Encrypt pueden ser referencias a otros objetos.
  it("un /Encrypt con /O, /U y /P como objetos aparte: pdf-protegido, no dañado", async () => {
    const { objetos, encrypt } = objetosCifrados(["INDIRECTO"]);
    const base = objetos.length;
    const valores: string[] = [];
    const indirecto = encrypt.replace(
      /\/(O|U|P) (<[0-9a-f]+>|-?\d+)/g,
      (_todo, clave: string, valor: string) => {
        valores.push(valor);
        return `/${clave} ${base + valores.length} 0 R`;
      },
    );
    expect(valores).toHaveLength(3);
    const raro = pdfClasico(
      [...objetos, ...valores, indirecto],
      `/Encrypt ${base + valores.length + 1} 0 R ${TRAILER_ID}`,
    );
    expect(await textosPdfjs(raro)).toEqual(["INDIRECTO"]);
    await seRechazaComoProtegido(raro);
  });

  // Un PDF cifrado sin /ID en el trailer (la especificación lo exige, pero hay
  // generadores que no lo ponen y entonces la clave se calcula con un /ID
  // vacío). pdf.js lo abre sin pedir nada. Como no se descifra, el /ID no
  // importa: está cifrado y bien hecho, así que protegido.
  it("cifrado solo de propietario y sin /ID: pdf-protegido", async () => {
    const sinId = pdfCifradoAMano(["SIN-ID"], {
      seguridad: { R: 3, id: new Uint8Array() },
      conId: false,
    });
    expect(await textosPdfjs(sinId)).toEqual(["SIN-ID"]);
    await seRechazaComoProtegido(sinId);
  });

  it.each([
    ["sin /O", (normal: string) => normal.replace(/\/O <[0-9a-f]+>/, "")],
    ["sin /U", (normal: string) => normal.replace(/\/U <[0-9a-f]+>/, "")],
    ["sin /P", (normal: string) => normal.replace(`/P ${P}`, "")],
    ["sin /R", (normal: string) => normal.replace("/R 3", "")],
    ["sin /V", (normal: string) => normal.replace("/V 2", "")],
    [
      "sin /Filter",
      (normal: string) => normal.replace("/Filter /Standard", ""),
    ],
    ["vacío", () => "<< >>"],
    [
      "con /V 3 (algoritmo sin publicar)",
      (n: string) => n.replace("/V 2", "/V 3"),
    ],
    ["con /V 7", (n: string) => n.replace("/V 2", "/V 7")],
    ["con /V 2.5", (n: string) => n.replace("/V 2", "/V 2.5")],
    ["con /R 99", (n: string) => n.replace("/R 3", "/R 99")],
    [
      "con /Length 41 (no es múltiplo de 8)",
      (n: string) => n.replace("/Length 128", "/Length 41"),
    ],
    [
      "con /Length 5 (en bytes, no en bits)",
      (n: string) => n.replace("/Length 128", "/Length 5"),
    ],
    [
      "con /O demasiado corto",
      (n: string) => n.replace(/\/O <[0-9a-f]+>/, "/O <00>"),
    ],
    [
      "con /V 4 y un /CFM que no existe",
      (n: string) =>
        n
          .replace("/V 2 /R 3 /Length 128", "/V 4 /R 4 /Length 128")
          .replace(
            / >>$/,
            " /CF << /StdCF << /CFM /Inventado >> >> /StmF /StdCF /StrF /StdCF >>",
          ),
    ],
  ])(
    "/Encrypt %s: falla como dañado, señalando ese archivo, nunca protegido ni desconocido",
    async (_caso, cambiar) => {
      const raro = pdfCifradoAMano(["ROTO"], { encrypt: cambiar });
      // Dañado y no protegido: un /Encrypt incompleto o con una /V, /R,
      // /Length o /CFM que no existe no se arregla con la contraseña (un lector
      // tampoco suele abrirlo), así que el consejo de pdf-protegido no
      // serviría; el de guardarlo de nuevo, quizá sí.
      expect(await unirYVer(BUENO_A, raro, BUENO_C)).toEqual({
        codigo: "pdf-danado",
        archivo: 1,
      });
    },
  );
});

describe("cifrado y revisiones incrementales", () => {
  it("un cifrado al que una revisión añade una página cifrada: pdf-protegido", async () => {
    const { cifrarObjeto } = prepararCifrado({ R: 3, id: ID });
    const base = pdfCifradoAMano(["REV-1"]);
    // El /Encrypt de la base es el objeto 6; la página nueva, 7 y 8.
    const revisado = anadirRevision(
      base,
      new Map<number, Objeto>([
        [2, "<< /Type /Pages /Kids [4 0 R 7 0 R] /Count 2 >>"],
        [7, `<< /Type /Page /Parent 2 0 R ${PAGINA_NORMAL} /Contents 8 0 R >>`],
        [
          8,
          {
            dict: "",
            datos: cifrarObjeto(8, "BT /F1 18 Tf 20 20 Td (REV-2) Tj ET"),
          },
        ],
      ]),
      `/Encrypt 6 0 R ${TRAILER_ID}`,
    );
    expect(await textosPdfjs(revisado)).toEqual(["REV-1", "REV-2"]);
    await seRechazaComoProtegido(revisado);
  });

  it("un PDF sin cifrar que una revisión cifra entero: pdf-protegido", async () => {
    const { O, U, cifrarObjeto } = prepararCifrado({ R: 3, id: ID });
    const base = pdfClasico(objetosDocumento(["VIEJO"]));
    const revisado = anadirRevision(
      base,
      new Map<number, Objeto>([
        [
          5,
          {
            dict: "",
            datos: cifrarObjeto(5, "BT /F1 18 Tf 20 20 Td (NUEVO) Tj ET"),
          },
        ],
        [6, diccionarioEncrypt({ R: 3, id: ID }, O, U)],
      ]),
      `/Encrypt 6 0 R ${TRAILER_ID}`,
    );
    expect(await textosPdfjs(revisado)).toEqual(["NUEVO"]);
    await seRechazaComoProtegido(revisado);
  });

  // Un PDF cifrado al que una revisión le quita el cifrado reescribiendo sus
  // objetos en claro, con un trailer nuevo sin /Encrypt. pdf.js (y qpdf) usan
  // el trailer más reciente y lo ven sin cifrar. pdf-lib junta todos los
  // trailers y ve el /Encrypt viejo. Ninguna vista sirve para dar por no
  // cifrado lo que otra ve cifrado: se rechaza de más (diferencia con el
  // servidor, apuntada en la decisión 0004).
  it("un cifrado al que una revisión le quita el cifrado: pdf-protegido", async () => {
    const base = pdfCifradoAMano(["CIFRADO"]);
    const descifrado = anadirRevision(
      base,
      new Map<number, Objeto>([[5, contenido("EN-CLARO")]]),
      TRAILER_ID,
    );
    expect(await textosPdfjs(descifrado)).toEqual(["EN-CLARO"]);
    await seRechazaComoProtegido(descifrado);
  });
});

describe("el trailer que vale (el del último startxref)", () => {
  it("como en un PDF linealizado: el último startxref apunta a un trailer anterior con /Encrypt y el último trailer solo trae /Size: pdf-protegido", async () => {
    const base = pdfCifradoAMano(["LINEAL"]);
    const final = bytes(
      `${latin1(base)}xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 7 >>\nstartxref\n${startxrefFinal(base)}\n%%EOF\n`,
    );
    expect(await textosPdfjs(final)).toEqual(["LINEAL"]);
    await seRechazaComoProtegido(final);
  });

  it("si el trailer más reciente no está completo (sin /Root), vale lo que lee pdf-lib: cifrado, pdf-protegido", async () => {
    const base = pdfCifradoAMano(["INCOMPLETO"]);
    const texto = latin1(base);
    const final = bytes(
      `${texto}xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 7 /Prev ${startxrefFinal(base)} >>\nstartxref\n${texto.length}\n%%EOF\n`,
    );
    await seRechazaComoProtegido(final);
  });

  it("V4 con /StmF y /StrF de nombre distinto pero que cifran igual: pdf-protegido", async () => {
    const dosNombres = pdfCifradoAMano(["DOS-NOMBRES"], {
      seguridad: { R: 4, id: ID },
      encrypt: (normal) =>
        normal
          .replace("/StrF /StdCF", "/StrF /Otro")
          .replace(
            ">> >> /StmF",
            ">> /Otro << /CFM /V2 /Length 16 >> >> /StmF",
          ),
    });
    expect(latin1(dosNombres)).toContain("/StrF /Otro");
    expect(latin1(dosNombres)).toContain("/Otro << /CFM /V2");
    await seRechazaComoProtegido(dosNombres);
  });
});

// --- Engañar a la detección del cifrado ----------------------------------------------

/** Desplazamiento al que apunta el último `startxref` del archivo. */
function startxrefFinal(datos: Uint8Array): number {
  return Number(/startxref\s+(\d+)\s+%%EOF\s*$/.exec(latin1(datos))?.[1]);
}

/** Un entero de `ancho` bytes, el más significativo primero (para `/W`). */
function enteroBinario(valor: number, ancho: number): string {
  let salida = "";
  for (let i = ancho - 1; i >= 0; i--) {
    salida += String.fromCharCode(Math.floor(valor / 256 ** i) % 256);
  }
  return salida;
}

/**
 * PDF 1.5 con xref stream sin comprimir (`/W [1 4 2]`) en vez de tabla y
 * trailer. Los objetos de `enObjStm` (diccionarios, no streams) van dentro de
 * un object stream sin comprimir; el resto, sueltos. El object stream es el
 * objeto n+1 y el xref stream, el n+2.
 */
function pdfConXrefStream(
  objetos: readonly Objeto[],
  {
    enObjStm = [],
    trailer = "",
  }: { readonly enObjStm?: readonly number[]; readonly trailer?: string } = {},
): Uint8Array<ArrayBuffer> {
  const numeroObjStm = objetos.length + 1;
  const numeroXref = objetos.length + 2;
  let texto = "%PDF-1.5\n%\xe2\xe3\xcf\xd3\n";
  const entradas: string[] = [
    enteroBinario(0, 1) + enteroBinario(0, 4) + enteroBinario(65535, 2),
  ];
  objetos.forEach((objeto, i) => {
    const numero = i + 1;
    const indice = enObjStm.indexOf(numero);
    if (indice >= 0) {
      entradas.push(
        enteroBinario(2, 1) +
          enteroBinario(numeroObjStm, 4) +
          enteroBinario(indice, 2),
      );
      return;
    }
    entradas.push(
      enteroBinario(1, 1) +
        enteroBinario(texto.length, 4) +
        enteroBinario(0, 2),
    );
    texto += cuerpo(numero, objeto);
  });
  let cabecera = "";
  let cuerpos = "";
  for (const numero of enObjStm) {
    cabecera += `${numero} ${cuerpos.length} `;
    cuerpos += `${objetos[numero - 1] as string}\n`;
  }
  entradas.push(
    enteroBinario(1, 1) + enteroBinario(texto.length, 4) + enteroBinario(0, 2),
  );
  texto += cuerpo(numeroObjStm, {
    dict: `/Type /ObjStm /N ${enObjStm.length} /First ${cabecera.length}`,
    datos: cabecera + cuerpos,
  });
  const inicioXref = texto.length;
  entradas.push(
    enteroBinario(1, 1) + enteroBinario(inicioXref, 4) + enteroBinario(0, 2),
  );
  texto += cuerpo(numeroXref, {
    dict: `/Type /XRef /Size ${numeroXref + 1} /W [1 4 2] /Root 1 0 R ${trailer}`,
    datos: entradas.join(""),
  });
  texto += `startxref\n${inicioXref}\n%%EOF\n`;
  return bytes(texto);
}

/**
 * Como `pdfCifradoAMano` (R3), pero devuelve los objetos y el diccionario
 * /Encrypt por separado para montarlos a mano.
 */
function objetosCifrados(marcas: readonly string[]) {
  const seguridad: Seguridad = { R: 3, id: ID };
  const { O, U, cifrarObjeto } = prepararCifrado(seguridad);
  const objetos = objetosDocumento(marcas).map((objeto, i) =>
    typeof objeto === "string"
      ? objeto
      : { dict: objeto.dict, datos: cifrarObjeto(i + 1, objeto.datos) },
  );
  return { objetos, encrypt: diccionarioEncrypt(seguridad, O, U) };
}

/**
 * Lo único que vale con un PDF raro: falla como protegido o dañado señalando
 * ese archivo, o se une enseñando lo mismo que pdf.js. Y si se une, ninguna
 * página es basura cifrada: cada una enseña una de las marcas que se pusieron.
 */
async function nuncaIlegible(
  raro: Uint8Array,
  marcas: readonly string[],
): Promise<void> {
  const desenlace = await unirYVer(BUENO_A, raro, BUENO_C);
  if ("codigo" in desenlace) {
    expect(["pdf-protegido", "pdf-danado"]).toContain(desenlace.codigo);
    expect(desenlace.archivo).toBe(1);
    return;
  }
  const vista = await textosPdfjs(raro);
  expect(desenlace.textos).toEqual(["A1", ...(vista ?? []), "C1"]);
  for (const texto of desenlace.textos.slice(1, -1)) {
    expect(marcas, "una página unida es basura cifrada").toContain(texto);
  }
}

describe("intentos de engañar a la detección del cifrado", () => {
  // La especificación deja escribir el /Encrypt directo en el trailer; pdf.js
  // lo descifra y el servidor (qpdf) lo da por protegido.
  it("/Encrypt como diccionario directo en el trailer (no como objeto aparte): pdf-protegido", async () => {
    const { objetos, encrypt } = objetosCifrados(["DIRECTO"]);
    const directo = pdfClasico(objetos, `/Encrypt ${encrypt} ${TRAILER_ID}`);
    expect(await textosPdfjs(directo)).toEqual(["DIRECTO"]);
    await seRechazaComoProtegido(directo);
  });

  it("/Encrypt como diccionario directo en un xref stream: pdf-protegido", async () => {
    const { objetos, encrypt } = objetosCifrados(["XREF-DIRECTO"]);
    const directo = pdfConXrefStream(objetos, {
      trailer: `/Encrypt ${encrypt} ${TRAILER_ID}`,
    });
    expect(await textosPdfjs(directo)).toEqual(["XREF-DIRECTO"]);
    await seRechazaComoProtegido(directo);
  });

  it("cifrado con xref stream y /Encrypt indirecto: pdf-protegido", async () => {
    const { objetos, encrypt } = objetosCifrados(["XREF"]);
    const conXref = pdfConXrefStream([...objetos, encrypt], {
      trailer: `/Encrypt ${objetos.length + 1} 0 R ${TRAILER_ID}`,
    });
    expect(await textosPdfjs(conXref)).toEqual(["XREF"]);
    await seRechazaComoProtegido(conXref);
  });

  // La especificación no deja guardar el /Encrypt en un object stream, pero
  // si el object stream va en claro, se puede leer: está cifrado.
  it("/Encrypt dentro de un object stream: pdf-protegido o pdf-danado, nunca unido", async () => {
    const { objetos, encrypt } = objetosCifrados(["OBJSTM"]);
    const numeroEncrypt = objetos.length + 1;
    const enObjStm = pdfConXrefStream([...objetos, encrypt], {
      enObjStm: [numeroEncrypt],
      trailer: `/Encrypt ${numeroEncrypt} 0 R ${TRAILER_ID}`,
    });
    const desenlace = await unirYVer(BUENO_A, enObjStm, BUENO_C);
    expect(desenlace).toHaveProperty("archivo", 1);
    expect(["pdf-protegido", "pdf-danado"]).toContain(
      "codigo" in desenlace ? desenlace.codigo : "unido",
    );
  });

  // Un stream no es un diccionario: pdf.js no descifra y enseña la página en
  // blanco; el servidor (qpdf) lo da por dañado.
  it("/Encrypt indirecto que apunta a un stream: nunca páginas ilegibles", async () => {
    const { objetos, encrypt } = objetosCifrados(["STREAM"]);
    const entradas = encrypt.slice(2, -2);
    const conStream = pdfClasico(
      [...objetos, { dict: entradas, datos: "" }],
      `/Encrypt ${objetos.length + 1} 0 R ${TRAILER_ID}`,
    );
    await nuncaIlegible(conStream, ["STREAM"]);
  });

  it.each([
    ["con el nombre escrito con #45 (/#45ncrypt)", "/#45ncrypt "],
    ["con nulos y saltos de página como separadores", "/Encrypt\x00\x0c"],
  ])("/Encrypt %s: pdf-protegido", async (_caso, clave) => {
    const { objetos, encrypt } = objetosCifrados(["NOMBRE"]);
    const raro = pdfClasico(
      [...objetos, encrypt],
      `${clave}${objetos.length + 1}\x0c0\x00R ${TRAILER_ID}`,
    );
    expect(await textosPdfjs(raro)).toEqual(["NOMBRE"]);
    await seRechazaComoProtegido(raro);
  });

  it("el trailer va tras un comentario y con comentarios dentro: pdf-protegido", async () => {
    const base = pdfCifradoAMano(["COMENTARIO"]);
    const raro = bytes(
      latin1(base).replace(
        "trailer\n<<",
        "trailer % el trailer\n<< % dentro\n",
      ),
    );
    expect(await textosPdfjs(raro)).toEqual(["COMENTARIO"]);
    await seRechazaComoProtegido(raro);
  });

  it("dos startxref al final con el mismo desplazamiento: pdf-protegido", async () => {
    const base = pdfCifradoAMano(["DOS-STARTXREF"]);
    const doble = bytes(
      `${latin1(base)}startxref\n${startxrefFinal(base)}\n%%EOF\n`,
    );
    await seRechazaComoProtegido(doble);
  });

  // Un PDF sin cifrar al que una revisión cifra (obj. 5 y su /Encrypt), con
  // un `startxref` de más al final que apunta a la tabla de la revisión vieja.
  // pdf.js (y qpdf) leen desde esa tabla: sin cifrar y con el contenido viejo.
  // pdf-lib se queda con la última copia de cada objeto en el archivo: la
  // cifrada.
  it("un startxref de más que apunta a la revisión sin cifrar: nunca páginas ilegibles", async () => {
    const { O, U, cifrarObjeto } = prepararCifrado({ R: 3, id: ID });
    const base = pdfClasico(objetosDocumento(["VIEJO"]));
    const revisado = anadirRevision(
      base,
      new Map<number, Objeto>([
        [
          5,
          {
            dict: "",
            datos: cifrarObjeto(5, "BT /F1 18 Tf 20 20 Td (NUEVO) Tj ET"),
          },
        ],
        [6, diccionarioEncrypt({ R: 3, id: ID }, O, U)],
      ]),
      `/Encrypt 6 0 R ${TRAILER_ID}`,
    );
    const vuelta = bytes(
      `${latin1(revisado)}startxref\n${startxrefFinal(base)}\n%%EOF\n`,
    );
    expect(await textosPdfjs(vuelta)).toEqual(["VIEJO"]);
    await nuncaIlegible(vuelta, ["VIEJO", "NUEVO"]);
  });

  it("un startxref de más que apunta a la revisión cifrada de un PDF ya descifrado: nunca páginas ilegibles", async () => {
    const base = pdfCifradoAMano(["CIFRADO"]);
    const descifrado = anadirRevision(
      base,
      new Map<number, Objeto>([[5, contenido("EN-CLARO")]]),
      TRAILER_ID,
    );
    const vuelta = bytes(
      `${latin1(descifrado)}startxref\n${startxrefFinal(base)}\n%%EOF\n`,
    );
    await nuncaIlegible(vuelta, ["CIFRADO", "EN-CLARO"]);
  });

  it("una revisión cuyo /Prev apunta a sí misma: pdf-protegido, sin colgarse", async () => {
    const base = pdfCifradoAMano(["BUCLE"]);
    const revisado = anadirRevision(
      base,
      new Map<number, Objeto>([[3, FUENTE]]),
      `/Encrypt 6 0 R ${TRAILER_ID}`,
    );
    const propio = startxrefFinal(revisado);
    const bucle = bytes(
      latin1(revisado).replace(
        `/Prev ${startxrefFinal(base)}`,
        `/Prev ${propio}`,
      ),
    );
    await seRechazaComoProtegido(bucle);
  });

  it("un PDF sin cifrar con /Prev en bucle entre dos revisiones: se une como lo ve pdf.js", async () => {
    // Hueco en el trailer de la base para escribir luego su /Prev sin mover
    // nada de lo que va detrás.
    const hueco = " ".repeat(24);
    const base = pdfClasico(objetosDocumento(["BUCLE-CLARO"]), hueco);
    const revisado = anadirRevision(
      base,
      new Map<number, Objeto>([[3, FUENTE]]),
    );
    // La base apunta con /Prev a la revisión, y la revisión a la base.
    const texto = latin1(revisado);
    const bucle = bytes(
      texto.replace(hueco, `/Prev ${startxrefFinal(revisado)}`.padEnd(24)),
    );
    expect(latin1(bucle)).not.toBe(texto);
    await seUneComoLoVePdfjs(bucle);
  });

  // Como la de «una revisión le quita el cifrado»: se rechaza de más.
  it("una revisión con xref stream que quita el cifrado de un PDF con trailer clásico: pdf-protegido", async () => {
    const base = pdfCifradoAMano(["CLASICO"]);
    let texto = latin1(base);
    const enClaro = texto.length;
    texto += cuerpo(5, contenido("XREF-EN-CLARO"));
    const inicioXref = texto.length;
    const entradas =
      enteroBinario(1, 1) +
      enteroBinario(enClaro, 4) +
      enteroBinario(0, 2) +
      enteroBinario(1, 1) +
      enteroBinario(inicioXref, 4) +
      enteroBinario(0, 2);
    texto += cuerpo(7, {
      dict: `/Type /XRef /Size 8 /W [1 4 2] /Index [5 1 7 1] /Root 1 0 R /Prev ${startxrefFinal(base)} ${TRAILER_ID}`,
      datos: entradas,
    });
    texto += `startxref\n${inicioXref}\n%%EOF\n`;
    const revisado = bytes(texto);
    expect(await textosPdfjs(revisado)).toEqual(["XREF-EN-CLARO"]);
    await seRechazaComoProtegido(revisado);
  });

  /**
   * Un PDF linealizado: el diccionario de linealización al principio y, tras
   * él, la tabla de la primera página, que pdf.js lee en vez de la del último
   * `startxref`. Las dos tablas tienen todos los objetos.
   */
  function linealizado(
    trailerPrimera: string,
    trailerFinal: string,
  ): Uint8Array<ArrayBuffer> {
    const { objetos, encrypt } = objetosCifrados(["LIN-1"]);
    const todos = [...objetos, encrypt];
    const numeroLineal = todos.length + 1;
    const tabla = (offsets: readonly number[]) =>
      `xref\n0 ${offsets.length + 1}\n0000000000 65535 f \n${offsets
        .map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`)
        .join("")}`;
    const montar = (largo: number, offsets: readonly number[]) => {
      let texto = "%PDF-1.4\n%\xe2\xe3\xcf\xd3\n";
      const inicioLineal = texto.length;
      texto += cuerpo(
        numeroLineal,
        `<< /Linearized 1 /L ${String(largo).padStart(10, "0")} /H [1 1] /O 4 /E 1 /N 1 /T 1 >>`,
      );
      texto += `${tabla([...offsets.slice(0, -1), inicioLineal])}trailer\n<< /Size ${numeroLineal + 1} /Root 1 0 R ${trailerPrimera} >>\nstartxref\n0\n%%EOF\n`;
      const nuevos: number[] = [];
      todos.forEach((objeto, i) => {
        nuevos.push(texto.length);
        texto += cuerpo(i + 1, objeto);
      });
      nuevos.push(inicioLineal);
      const inicioFinal = texto.length;
      texto += `${tabla(nuevos)}trailer\n<< /Size ${numeroLineal + 1} ${trailerFinal} >>\nstartxref\n${inicioFinal}\n%%EOF\n`;
      return { texto, nuevos };
    };
    // Dos pasadas: los tamaños son de ancho fijo, así que la segunda cuadra.
    const primera = montar(0, new Array(numeroLineal).fill(0));
    const segunda = montar(primera.texto.length, primera.nuevos);
    return bytes(segunda.texto);
  }

  // pdf.js lee un linealizado desde la tabla de la primera página (la que va
  // detrás del diccionario de linealización), no desde el último startxref:
  // ve el /Encrypt y lo descifra.
  it("linealizado con /Encrypt solo en el trailer de la primera página y el último startxref en la tabla principal: nunca páginas ilegibles", async () => {
    const raro = linealizado(
      `/Encrypt 6 0 R ${TRAILER_ID}`,
      `/Root 1 0 R ${TRAILER_ID}`,
    );
    expect(await textosPdfjs(raro)).toEqual(["LIN-1"]);
    await nuncaIlegible(raro, ["LIN-1"]);
  });

  it("linealizado con /Encrypt en los dos trailers: pdf-protegido", async () => {
    const raro = linealizado(
      `/Encrypt 6 0 R ${TRAILER_ID}`,
      `/Root 1 0 R /Encrypt 6 0 R ${TRAILER_ID}`,
    );
    expect(await textosPdfjs(raro)).toEqual(["LIN-1"]);
    await seRechazaComoProtegido(raro);
  });

  // Sin tabla ni trailer, pdf-lib recupera el catálogo buscándolo entre los
  // objetos, pero no sabe que hay un /Encrypt.
  it("cifrado de verdad, pero sin xref, trailer ni startxref (recuperación): nunca páginas ilegibles", async () => {
    const { objetos, encrypt } = objetosCifrados(["SIN-TRAILER"]);
    const completo = latin1(pdfClasico([...objetos, encrypt], TRAILER_ID));
    const sinTrailer = bytes(completo.slice(0, completo.indexOf("xref\n")));
    await nuncaIlegible(sinTrailer, ["SIN-TRAILER"]);
  });

  it("cifrado de verdad con trailer pero sin xref ni startxref: pdf-protegido", async () => {
    const base = latin1(pdfCifradoAMano(["SOLO-TRAILER"]));
    const sinTabla = bytes(
      base.slice(0, base.indexOf("xref\n")) +
        base.slice(base.indexOf("trailer\n"), base.indexOf("startxref")),
    );
    await seRechazaComoProtegido(sinTabla);
  });

  // pdf-lib no sabe leer un xref stream sin /W y recupera los objetos
  // buscándolos, sin trailer: el diccionario de cifrado sigue ahí.
  it("AES-128 con object streams y el /W del xref stream roto: nunca páginas ilegibles", async () => {
    const documento = await PDFDocument.load(
      pdfClasico(objetosDocumento(["W-ROTO"])),
    );
    documento.encrypt({
      ownerPassword: "propietario-de-prueba",
      algorithm: "AES-128",
    });
    const cifrado = latin1(await documento.save({ useObjectStreams: true }));
    expect(cifrado).toContain("/W [");
    const roto = bytes(cifrado.replace("/W [", "/X ["));
    await nuncaIlegible(roto, ["W-ROTO"]);
    expect(await unirYVer(BUENO_A, roto, BUENO_C)).toHaveProperty(
      "codigo",
      "pdf-protegido",
    );
  });

  it("cifrado con el último startxref más allá del final del archivo: pdf-protegido", async () => {
    const base = latin1(pdfCifradoAMano(["LEJOS"]));
    const lejos = bytes(base.replace(/startxref\n\d+/, "startxref\n999999999"));
    await seRechazaComoProtegido(lejos);
  });
});

describe("objetos cifrados y sin cifrar en el mismo archivo", () => {
  it("un stream que no se cifró en un PDF cifrado: pdf-protegido, no se une con basura", async () => {
    // El contenido de la página 2 (objeto 7) se escribió en claro, mal. Un
    // lector lo «descifra» y le sale basura: la página sale en blanco en
    // pdf.js. Como no se descifra, manda el /Encrypt: protegido.
    const mezclado = pdfCifradoAMano(["BIEN", "MAL"], {
      cifrar: (numero) => numero !== 7,
    });
    const vista = await textosPdfjs(mezclado);
    expect(vista?.[0]).toBe("BIEN");
    expect(vista?.[1]).not.toBe("MAL");
    await seRechazaComoProtegido(mezclado);
  });
});

// --- Basura detrás de un PDF válido ------------------------------------------------

describe("un PDF válido seguido de basura", () => {
  const VALIDO = pdfClasico(objetosDocumento(["VALIDO-1", "VALIDO-2"]));

  it.each([
    ["ceros", "\x00".repeat(4096)],
    [
      "una página web",
      "<html><body><h1>404</h1><p>No encontrado</p></body></html>\n",
    ],
    [
      "bytes al azar",
      latin1(
        Uint8Array.from({ length: 3000 }, (_, i) => (i * 7919 + 13) % 251),
      ),
    ],
    ["otro %%EOF suelto", "%%EOF\n%%EOF\n"],
    ["la cabecera de otro PDF sin nada más", "%PDF-1.7\n"],
    [
      "palabras clave del formato sueltas",
      "endobj endstream xref trailer << >> obj stream\n",
    ],
  ])("con %s detrás: se une como lo ve pdf.js", async (_caso, basura) => {
    await seUneComoLoVePdfjs(juntar(VALIDO, bytes(basura)));
  });

  it("dos PDF enteros pegados uno detrás de otro: se une como lo ve pdf.js", async () => {
    const pegados = juntar(
      VALIDO,
      pdfClasico(objetosDocumento(["SEGUNDO-1", "SEGUNDO-2", "SEGUNDO-3"])),
    );
    await seUneComoLoVePdfjs(pegados);
  });
});

// --- Fallos en una página concreta -------------------------------------------------

/** Un PDF de 3 páginas cuya página `rota` (desde 0) tiene el diccionario cambiado. */
function conPaginaRota(
  rota: number,
  diccionario: string,
): Uint8Array<ArrayBuffer> {
  const objetos = objetosDocumento(["P1", "P2", "P3"]);
  objetos[3 + 2 * rota] = diccionario;
  return pdfClasico(objetos);
}

describe("el fallo está en una página concreta de un archivo de una lista de 3", () => {
  it.each([0, 1, 2])(
    "si el archivo en la posición %i tiene su 3.ª página rota, se señala ese y no otro",
    async (posicion) => {
      const roto = conPaginaRota(2, "[ /Esto /no /es /una /pagina ]");
      const lista = [BUENO_A, BUENO_A, BUENO_C];
      lista[posicion] = roto;
      expect(await unirYVer(...lista)).toEqual({
        codigo: "pdf-danado",
        archivo: posicion,
      });
    },
  );

  it.each([
    ["una hoja marcada /Pages sin /Kids", "<< /Type /Pages /Count 1 >>"],
    [
      "una página cuyo /Kids no es una lista",
      `<< /Type /Page /Parent 2 0 R ${PAGINA_NORMAL} /Kids 5 /Contents 7 0 R >>`,
    ],
    ["un número en vez de una página", "42"],
    ["null en vez de una página", "null"],
  ])(
    "%s en el 2.º archivo: o se une como lo ve pdf.js o falla señalándolo",
    async (_caso, diccionario) => {
      const roto = conPaginaRota(1, diccionario);
      const desenlace = await unirYVer(BUENO_A, roto, BUENO_C);
      if ("textos" in desenlace) {
        // Nunca un resultado al que le falte una página sin avisar.
        expect(desenlace.textos).toEqual([
          "A1",
          ...((await textosPdfjs(roto)) ?? ["(pdf.js no lo abre)"]),
          "C1",
        ]);
      } else {
        expect(desenlace).toEqual({ codigo: "pdf-danado", archivo: 1 });
      }
    },
  );

  it("una página con listas anidadas 100 000 niveles: pdf-danado de ese archivo, sin colgarse", async () => {
    const profundidad = 100_000;
    const nido = `${"[".repeat(profundidad)}${"]".repeat(profundidad)}`;
    const roto = conPaginaRota(
      1,
      `<< /Type /Page /Parent 2 0 R ${PAGINA_NORMAL} /Contents 7 0 R /Nido ${nido} >>`,
    );
    const desenlace = await unirYVer(BUENO_A, roto, BUENO_C);
    if ("textos" in desenlace) {
      expect(desenlace.textos).toEqual(["A1", "P1", "P2", "P3", "C1"]);
    } else {
      expect(desenlace).toEqual({ codigo: "pdf-danado", archivo: 1 });
    }
  }, 30_000);

  it("una página con diccionarios anidados 100 000 niveles: no se queda en desconocido", async () => {
    const profundidad = 100_000;
    const nido = `${"<< /A ".repeat(profundidad)}1${" >>".repeat(profundidad)}`;
    const roto = conPaginaRota(
      1,
      `<< /Type /Page /Parent 2 0 R ${PAGINA_NORMAL} /Contents 7 0 R /Nido ${nido} >>`,
    );
    const desenlace = await unirYVer(BUENO_A, roto, BUENO_C);
    if ("textos" in desenlace) {
      expect(desenlace.textos).toEqual(["A1", "P1", "P2", "P3", "C1"]);
    } else {
      expect(desenlace).toEqual({ codigo: "pdf-danado", archivo: 1 });
    }
  }, 30_000);
});

// --- Lo que llega al motor sin pasar por la validación --------------------------------

describe("bytes que el worker recibe sin validar", () => {
  async function respuestaFinal(
    entradas: ArrayBuffer[],
  ): Promise<RespuestaUnion | undefined> {
    const respuestas: RespuestaUnion[] = [];
    await atenderPeticion({ entradas, paginasMaximas: 500 }, (respuesta) =>
      respuestas.push(respuesta),
    );
    return respuestas.at(-1);
  }

  /** Un `ArrayBuffer` que ya se ha transferido: se queda con 0 bytes. */
  function transferido(): ArrayBuffer {
    const original = new ArrayBuffer(64);
    structuredClone(original, { transfer: [original] });
    return original;
  }

  it.each([
    ["0 bytes", () => new ArrayBuffer(0)],
    ["solo «%PDF-»", () => bytes("%PDF-").buffer],
    ["un ArrayBuffer ya transferido", transferido],
  ])("%s en la posición 1: pdf-danado de ese archivo", async (_caso, roto) => {
    expect(
      await respuestaFinal([
        BUENO_A.slice().buffer,
        roto(),
        BUENO_C.slice().buffer,
      ]),
    ).toEqual({ tipo: "error", codigo: "pdf-danado", archivo: 1 });
  });
});

// --- Cifrados con object streams ----------------------------------------------------

describe("cifrados con object streams (como guardan casi todos los programas hoy)", () => {
  it.each(["RC4-128", "AES-128", "AES-256"] as const)(
    "%s solo de propietario, con object streams: pdf-protegido",
    async (algoritmo) => {
      const documento = await PDFDocument.load(
        pdfClasico(objetosDocumento(["OBJSTM-1", "OBJSTM-2"])),
      );
      documento.encrypt({
        ownerPassword: "propietario-de-prueba",
        algorithm: algoritmo,
        allowWeakCryptography: true,
      });
      const cifrado = await documento.save({ useObjectStreams: true });
      expect(latin1(cifrado)).toContain("/ObjStm");
      expect(latin1(cifrado)).not.toContain("OBJSTM-1");
      expect(await textosPdfjs(cifrado)).toEqual(["OBJSTM-1", "OBJSTM-2"]);
      await seRechazaComoProtegido(cifrado);
    },
  );
});

// --- Cancelar justo después de «en marcha» --------------------------------------------

/** Worker de mentira: responde lo que diga la prueba y nada más. */
class WorkerManual extends EventTarget {
  static instancias: WorkerManual[] = [];
  terminado = false;

  constructor() {
    super();
    WorkerManual.instancias.push(this);
  }

  postMessage() {}

  responder(respuesta: RespuestaUnion) {
    this.dispatchEvent(new MessageEvent("message", { data: respuesta }));
  }

  terminate() {
    this.terminado = true;
  }
}

describe("cancelar justo después de «en marcha»", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("con worker: cancelado, el worker se termina y lo que responda después no cuenta", async () => {
    WorkerManual.instancias = [];
    vi.stubGlobal("Worker", WorkerManual);
    const controlador = new AbortController();
    const promesa = ejecutarHerramienta(
      unir,
      [archivo(BUENO_A, "a.pdf"), archivo(BUENO_C, "c.pdf")],
      {},
      { senal: controlador.signal },
    );
    await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
    const [worker] = WorkerManual.instancias;
    worker.responder({ tipo: "en-marcha" });
    controlador.abort();
    // Respuestas que ya estaban en camino cuando se canceló.
    worker.responder({ tipo: "error", codigo: "pdf-danado", archivo: 1 });
    worker.dispatchEvent(new Event("error", { cancelable: true }));
    const error = await promesa.then(
      () => undefined,
      (motivo: unknown) => motivo,
    );
    expect(error).toBeInstanceOf(ErrorHerramienta);
    expect((error as ErrorHerramienta).codigo).toBe("cancelado");
    expect(worker.terminado).toBe(true);
  });

  it("sin worker: cancelar tras el primer archivo da cancelado aunque el siguiente esté dañado", async () => {
    const controlador = new AbortController();
    const promesa = ejecutarHerramienta(
      unir,
      [
        archivo(BUENO_A, "a.pdf"),
        archivo(bytes("%PDF-1.7\nroto\n"), "roto.pdf"),
        archivo(BUENO_C, "c.pdf"),
      ],
      {},
      {
        senal: controlador.signal,
        avisarProgreso: () => controlador.abort(),
      },
    );
    const error = await promesa.then(
      () => undefined,
      (motivo: unknown) => motivo,
    );
    expect(error).toBeInstanceOf(ErrorHerramienta);
    expect((error as ErrorHerramienta).codigo).toBe("cancelado");
  });
});
