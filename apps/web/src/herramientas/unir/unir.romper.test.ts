/**
 * Intentos de romper los errores de unir (tarea 08) con PDF raros escritos a
 * mano en la propia prueba (nunca documentos reales): cifrados hechos a mano
 * con `/Encrypt` incompleto o raro, cifrado en revisiones incrementales,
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
    "%s, solo de propietario: se une con su texto",
    async (_caso, seguridad) => {
      const cifrado = pdfCifradoAMano(["CIF-1", "CIF-2"], { seguridad });
      // El cifrado hecho a mano es de verdad: el texto no está en claro.
      expect(latin1(cifrado)).not.toContain("CIF-1");
      expect(await textosPdfjs(cifrado)).toEqual(["CIF-1", "CIF-2"]);
      await seUneComoLoVePdfjs(cifrado);
    },
  );

  // pdf-lib descifra los streams con el filtro de las cadenas
  // (`CipherTransform.decryptBytes` usa siempre `StringCipherConstructor`), no
  // con el de `/StmF`. Si los dos filtros cifran distinto, el contenido de las
  // páginas saldría «descifrado» con el filtro equivocado: páginas en blanco
  // sin avisar. pdf.js lo lee bien. Hasta que se arregle en pdf-lib, `abrirPdf`
  // lo rechaza como protegido: mejor un error claro que un resultado mal (el
  // consejo de guardar una copia sin protección sí sirve, porque un lector lo
  // abre sin pedir nada).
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
    "V4 con %s: pdf-protegido de ese archivo, no páginas en blanco",
    async (_caso, encrypt, cifrarStreams) => {
      const raro = pdfCifradoAMano(["FILTROS-1"], {
        seguridad: { R: 4, id: ID },
        cifrar: () => cifrarStreams,
        encrypt,
      });
      expect(await textosPdfjs(raro)).toEqual(["FILTROS-1"]);
      expect(await unirYVer(BUENO_A, raro, BUENO_C)).toEqual({
        codigo: "pdf-protegido",
        archivo: 1,
      });
    },
  );

  it("V4 con un filtro /CFM /None (cifrado que no cifra): se une con su texto", async () => {
    const nulo = pdfCifradoAMano(["NONE-1"], {
      seguridad: { R: 4, id: ID },
      cifrar: () => false,
      encrypt: (normal) => normal.replace("/CFM /V2", "/CFM /None"),
    });
    await seUneComoLoVePdfjs(nulo);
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

  // Según la especificación (ISO 32000-1, 7.3.7), un /Encrypt que no es un
  // diccionario no cifra nada: pdf.js lo abre como un PDF normal. pdf-lib solo
  // mira si `lookup(Encrypt)` da algo (un número o una lista cuentan), así que
  // `abrirPdf` solo lo trata como cifrado si es un `PDFDict`.
  it.each([
    ["un número", "/Encrypt 5"],
    ["una lista", "/Encrypt []"],
  ])("un PDF sin cifrar con /Encrypt %s se une", async (_caso, entrada) => {
    const raro = pdfClasico(
      objetosDocumento(["NO-CIFRADO"]),
      `${entrada} ${TRAILER_ID}`,
    );
    await seUneComoLoVePdfjs(raro);
  });

  // Un PDF cifrado sin /ID en el trailer (la especificación lo exige, pero hay
  // generadores que no lo ponen y entonces la clave se calcula con un /ID
  // vacío). pdf.js lo abre sin pedir nada. pdf-lib, al descifrar, hace
  // `lookup(trailerInfo.ID, PDFArray)` y lanza; `abrirPdf` le añade un /ID
  // vacío al final, como hace pdf.js.
  it("cifrado solo de propietario y sin /ID: se une como lo ve pdf.js", async () => {
    const sinId = pdfCifradoAMano(["SIN-ID"], {
      seguridad: { R: 3, id: new Uint8Array() },
      conId: false,
    });
    expect(await textosPdfjs(sinId)).toEqual(["SIN-ID"]);
    await seUneComoLoVePdfjs(sinId);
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
  ])(
    "/Encrypt %s: falla como dañado, señalando ese archivo, nunca desconocido",
    async (_caso, cambiar) => {
      const raro = pdfCifradoAMano(["ROTO"], { encrypt: cambiar });
      const desenlace = await unirYVer(BUENO_A, raro, BUENO_C);
      if ("textos" in desenlace) {
        // Si se une, que sea porque se ve como en pdf.js.
        expect(desenlace.textos).toEqual([
          "A1",
          ...((await textosPdfjs(raro)) ?? ["(pdf.js no lo abre)"]),
          "C1",
        ]);
      } else {
        // Dañado y no protegido: un /Encrypt incompleto o con una /V o /R que
        // no existe no se arregla con la contraseña (un lector tampoco suele
        // abrirlo), así que el consejo de pdf-protegido no serviría; el de
        // guardarlo de nuevo, quizá sí.
        expect(desenlace).toEqual({ codigo: "pdf-danado", archivo: 1 });
      }
    },
  );
});

describe("cifrado y revisiones incrementales", () => {
  it("un cifrado al que una revisión añade una página cifrada: salen las dos", async () => {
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
    await seUneComoLoVePdfjs(revisado);
  });

  it("un PDF sin cifrar que una revisión cifra entero: se une con su texto", async () => {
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
    await seUneComoLoVePdfjs(revisado);
  });

  // Raro, pero daba un resultado mal sin avisar: un PDF cifrado al que una
  // revisión le quita el cifrado reescribiendo sus objetos en claro, con un
  // trailer nuevo sin /Encrypt. pdf.js (y qpdf) usan el trailer más reciente y
  // lo ven sin cifrar. pdf-lib junta todos los trailers (`Encrypt` nuevo ||
  // `Encrypt` viejo) y «descifraba» los objetos que ya estaban en claro.
  // `abrirPdf` mira el trailer al que apunta el último `startxref`: si está
  // completo y no trae /Encrypt, lo abre sin descifrar.
  it("un cifrado al que una revisión le quita el cifrado: se ve como en pdf.js", async () => {
    const base = pdfCifradoAMano(["CIFRADO"]);
    const descifrado = anadirRevision(
      base,
      new Map<number, Objeto>([[5, contenido("EN-CLARO")]]),
      TRAILER_ID,
    );
    expect(await textosPdfjs(descifrado)).toEqual(["EN-CLARO"]);
    await seUneComoLoVePdfjs(descifrado);
  });
});

describe("el trailer que vale (el del último startxref)", () => {
  /** Desplazamiento de la tabla xref a la que apunta el último `startxref`. */
  function ultimoStartxref(datos: Uint8Array): number {
    return Number(/startxref\s+(\d+)\s+%%EOF\s*$/.exec(latin1(datos))?.[1]);
  }

  it("como en un PDF linealizado: el último startxref apunta a un trailer anterior con /Encrypt y el último trailer solo trae /Size", async () => {
    const base = pdfCifradoAMano(["LINEAL"]);
    const final = bytes(
      `${latin1(base)}xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 7 >>\nstartxref\n${ultimoStartxref(base)}\n%%EOF\n`,
    );
    expect(await textosPdfjs(final)).toEqual(["LINEAL"]);
    await seUneComoLoVePdfjs(final);
  });

  it("si el trailer más reciente no está completo (sin /Root), vale lo que lee pdf-lib", async () => {
    const base = pdfCifradoAMano(["INCOMPLETO"]);
    const texto = latin1(base);
    const final = bytes(
      `${texto}xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 7 /Prev ${ultimoStartxref(base)} >>\nstartxref\n${texto.length}\n%%EOF\n`,
    );
    expect(await unirYVer(BUENO_A, final, BUENO_C)).toEqual({
      textos: ["A1", "INCOMPLETO", "C1"],
    });
  });

  it("V4 con /StmF y /StrF de nombre distinto pero que cifran igual: se une con su texto", async () => {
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
    await seUneComoLoVePdfjs(dosNombres);
  });
});

describe("objetos cifrados y sin cifrar en el mismo archivo", () => {
  it("un stream que no se cifró en un PDF cifrado: no se une en silencio con basura", async () => {
    // El contenido de la página 2 (objeto 7) se escribió en claro, mal. Un
    // lector lo «descifra» y le sale basura: la página sale en blanco en
    // pdf.js. El resultado no debe enseñar otra cosa que lo que ve pdf.js.
    const mezclado = pdfCifradoAMano(["BIEN", "MAL"], {
      cifrar: (numero) => numero !== 7,
    });
    const vista = await textosPdfjs(mezclado);
    expect(vista?.[0]).toBe("BIEN");
    expect(vista?.[1]).not.toBe("MAL");
    const desenlace = await unirYVer(BUENO_A, mezclado, BUENO_C);
    if ("textos" in desenlace) {
      expect(desenlace.textos).toEqual(["A1", ...(vista ?? []), "C1"]);
    } else {
      expect(desenlace).toEqual({ codigo: "pdf-danado", archivo: 1 });
    }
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
    "%s solo de propietario, con object streams: se une con su texto",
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
      await seUneComoLoVePdfjs(cifrado);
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
