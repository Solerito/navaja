/**
 * Unir con PDF raros, escritos a mano en la propia prueba (nunca documentos
 * reales). El resultado se comprueba con pdf.js, un lector distinto del que
 * une: número de páginas, texto de cada una (hace de marca para el orden),
 * caja visible y giro.
 */
import { PDFDocument, PDFName } from "@cantoo/pdf-lib";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import {
  type CodigoError,
  ErrorHerramienta,
  ejecutarHerramienta,
} from "../contrato";
import { unir } from ".";
import type { PeticionUnion, RespuestaUnion } from "./protocolo";

beforeAll(async () => {
  // La primera carga de pdf.js tarda: que no cuente en la primera prueba.
  await import("pdfjs-dist/legacy/build/pdf.mjs");
}, 120_000);

afterEach(() => {
  vi.unstubAllGlobals();
});

// --- Construcción de PDF a mano ---------------------------------------------

/** Un objeto indirecto: un diccionario o un stream (su /Length se calcula). */
type Objeto = string | { readonly dict: string; readonly datos: string };

/** Todo es latin1: un carácter es un byte y los offsets cuadran. */
function bytes(texto: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(texto, (caracter) => caracter.charCodeAt(0));
}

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

interface Pagina {
  readonly marca: string;
  /** Entradas extra del diccionario de la página. */
  readonly extra?: string;
  /** Sin /MediaBox ni /Resources propios: los hereda del árbol. */
  readonly hereda?: boolean;
}

/**
 * Objetos de un documento: 1 catálogo, 2 árbol de páginas, 3 fuente, y una
 * página con su contenido por cada entrada (4 y 5, 6 y 7…).
 */
function objetosDocumento(
  paginas: readonly Pagina[],
  extraArbol = "",
): Objeto[] {
  const hijos = paginas.map((_, i) => `${4 + 2 * i} 0 R`).join(" ");
  const objetos: Objeto[] = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Kids [${hijos}] /Count ${paginas.length} ${extraArbol} >>`,
    FUENTE,
  ];
  paginas.forEach(({ marca, extra = "", hereda = false }, i) => {
    const propios = hereda
      ? ""
      : "/MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >>";
    objetos.push(
      `<< /Type /Page /Parent 2 0 R ${propios} /Contents ${5 + 2 * i} 0 R ${extra} >>`,
      contenido(marca),
    );
  });
  return objetos;
}

interface OpcionesClasico {
  /** Todos los offsets de la tabla xref y el startxref apuntan a sitios falsos. */
  readonly offsetsRotos?: boolean;
}

/** PDF 1.4 con tabla xref clásica. */
function pdfClasico(
  objetos: readonly Objeto[],
  { offsetsRotos = false }: OpcionesClasico = {},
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
    const falso = offsetsRotos ? 7 : offset;
    texto += `${String(falso).padStart(10, "0")} 00000 n \n`;
  }
  texto += `trailer\n<< /Size ${objetos.length + 1} /Root 1 0 R >>\n`;
  texto += `startxref\n${offsetsRotos ? 3 : inicioXref}\n%%EOF\n`;
  return bytes(texto);
}

/**
 * Añade una revisión incremental: los objetos nuevos o cambiados van al final
 * con su propia sección xref y un trailer con /Prev a la anterior.
 */
function anadirRevision(
  base: Uint8Array,
  cambios: ReadonlyMap<number, Objeto>,
): Uint8Array<ArrayBuffer> {
  let texto = String.fromCharCode(...base);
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
  texto += `trailer\n<< /Size ${nuevoTamano} /Root 1 0 R /Prev ${previo} >>\n`;
  texto += `startxref\n${inicioXref}\n%%EOF\n`;
  return bytes(texto);
}

/**
 * PDF 1.5 sin tabla xref: los diccionarios van dentro de un object stream y
 * la referencia cruzada es un xref stream binario (/W [1 4 2]). Sin compresión,
 * que también es válido.
 */
function pdfConXrefStream(objetos: readonly Objeto[]): Uint8Array<ArrayBuffer> {
  const numeroObjStm = objetos.length + 1;
  const numeroXref = objetos.length + 2;
  const dentro = objetos
    .map((objeto, i) => ({ objeto, numero: i + 1 }))
    .filter(({ objeto }) => typeof objeto === "string");
  let cabecera = "";
  let cuerpos = "";
  for (const { objeto, numero } of dentro) {
    cabecera += `${numero} ${cuerpos.length} `;
    cuerpos += `${objeto as string}\n`;
  }
  const objStm = {
    dict: `/Type /ObjStm /N ${dentro.length} /First ${cabecera.length}`,
    datos: cabecera + cuerpos,
  };

  let texto = "%PDF-1.5\n%\xe2\xe3\xcf\xd3\n";
  const entradas = new Map<number, [number, number, number]>();
  entradas.set(0, [0, 0, 0xffff]);
  dentro.forEach(({ numero }, indice) => {
    entradas.set(numero, [2, numeroObjStm, indice]);
  });
  objetos.forEach((objeto, i) => {
    if (typeof objeto !== "string") {
      entradas.set(i + 1, [1, texto.length, 0]);
      texto += cuerpo(i + 1, objeto);
    }
  });
  entradas.set(numeroObjStm, [1, texto.length, 0]);
  texto += cuerpo(numeroObjStm, objStm);
  const inicioXref = texto.length;
  entradas.set(numeroXref, [1, inicioXref, 0]);

  let tabla = "";
  for (let numero = 0; numero <= numeroXref; numero++) {
    const [tipo, campo2, campo3] = entradas.get(numero) ?? [0, 0, 0];
    tabla += String.fromCharCode(
      tipo,
      (campo2 >>> 24) & 0xff,
      (campo2 >>> 16) & 0xff,
      (campo2 >>> 8) & 0xff,
      campo2 & 0xff,
      (campo3 >>> 8) & 0xff,
      campo3 & 0xff,
    );
  }
  texto += cuerpo(numeroXref, {
    dict: `/Type /XRef /Size ${numeroXref + 1} /W [1 4 2] /Root 1 0 R`,
    datos: tabla,
  });
  texto += `startxref\n${inicioXref}\n%%EOF\n`;
  return bytes(texto);
}

function archivo(datos: Uint8Array, nombre = "prueba.pdf"): File {
  return new File([datos as Uint8Array<ArrayBuffer>], nombre, {
    type: "application/pdf",
  });
}

/** PDF hecho con pdf-lib: una página por ancho, sin object streams. */
async function pdfConAnchos(anchos: readonly number[]): Promise<Uint8Array> {
  const documento = await PDFDocument.create();
  for (const ancho of anchos) {
    documento.addPage([ancho, 500]);
  }
  return documento.save({ useObjectStreams: false });
}

async function pdfDePaginas(paginas: number): Promise<File> {
  return archivo(await pdfConAnchos(Array(paginas).fill(100)));
}

// --- Lectura con pdf.js ------------------------------------------------------

interface PaginaVista {
  readonly texto: string;
  /** Caja visible (CropBox recortada por MediaBox), como la calcula pdf.js. */
  readonly caja: readonly number[];
  readonly giro: number;
}

async function verConPdfjs(datos: Uint8Array | Blob): Promise<PaginaVista[]> {
  const { getDocument } = await import("pdfjs-dist/legacy/build/pdf.mjs");
  const copia =
    datos instanceof Blob
      ? new Uint8Array(await datos.arrayBuffer())
      : datos.slice();
  const tarea = getDocument({ data: copia, verbosity: 0 });
  try {
    const documento = await tarea.promise;
    const paginas: PaginaVista[] = [];
    for (let numero = 1; numero <= documento.numPages; numero++) {
      const pagina = await documento.getPage(numero);
      const { items } = await pagina.getTextContent();
      paginas.push({
        texto: items
          .map((item) => ("str" in item ? item.str : ""))
          .join("")
          .trim(),
        caja: [...pagina.view],
        giro: pagina.rotate,
      });
    }
    return paginas;
  } finally {
    await tarea.destroy();
  }
}

async function textos(datos: Blob): Promise<string[]> {
  return (await verConPdfjs(datos)).map(({ texto }) => texto);
}

async function unirBytes(...entradas: Uint8Array[]): Promise<Blob> {
  const resultado = await ejecutarHerramienta(
    unir,
    entradas.map((datos, i) => archivo(datos, `${i}.pdf`)),
    {},
  );
  return resultado.datos;
}

async function codigoDeError(promesa: Promise<unknown>): Promise<CodigoError> {
  const error = await promesa.then(
    () => undefined,
    (motivo: unknown) => motivo,
  );
  expect(error).toBeInstanceOf(ErrorHerramienta);
  return (error as ErrorHerramienta).codigo;
}

/** Lo que se ve de cada página debe ser igual antes y después de unir. */
async function seVeIgualTrasUnir(...entradas: Uint8Array[]): Promise<void> {
  const esperado: PaginaVista[] = [];
  for (const datos of entradas) {
    esperado.push(...(await verConPdfjs(datos)));
  }
  expect(await verConPdfjs(await unirBytes(...entradas))).toEqual(esperado);
}

// --- Pruebas -----------------------------------------------------------------

describe("unir PDF con estructuras distintas", () => {
  it("con tabla xref clásica: todas las páginas, en orden", async () => {
    const a = pdfClasico(objetosDocumento([{ marca: "A1" }, { marca: "A2" }]));
    const b = pdfClasico(objetosDocumento([{ marca: "B1" }]));
    expect(await textos(await unirBytes(a, b))).toEqual(["A1", "A2", "B1"]);
    expect(await textos(await unirBytes(b, a))).toEqual(["B1", "A1", "A2"]);
  });

  it("con xref stream y object stream (PDF 1.5)", async () => {
    const a = pdfConXrefStream(
      objetosDocumento([{ marca: "X1" }, { marca: "X2" }]),
    );
    const b = pdfClasico(objetosDocumento([{ marca: "C1" }]));
    // pdf.js lee el archivo hecho a mano: la prueba no se engaña a sí misma.
    expect((await verConPdfjs(a)).map(({ texto }) => texto)).toEqual([
      "X1",
      "X2",
    ]);
    expect(await textos(await unirBytes(b, a))).toEqual(["C1", "X1", "X2"]);
  });

  it("con una revisión incremental que cambia una página, sale la versión nueva", async () => {
    const original = pdfClasico(objetosDocumento([{ marca: "VIEJA" }]));
    const revisado = anadirRevision(
      original,
      new Map([[5, contenido("NUEVA")]]),
    );
    const otro = pdfClasico(objetosDocumento([{ marca: "B1" }]));
    expect(await textos(await unirBytes(revisado, otro))).toEqual([
      "NUEVA",
      "B1",
    ]);
  });

  it("con una revisión incremental que añade una página, salen las dos", async () => {
    const original = pdfClasico(objetosDocumento([{ marca: "R1" }]));
    const revisado = anadirRevision(
      original,
      new Map<number, Objeto>([
        [2, "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>"],
        [
          6,
          "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 7 0 R >>",
        ],
        [7, contenido("R2")],
      ]),
    );
    const otro = pdfClasico(objetosDocumento([{ marca: "B1" }]));
    expect(await textos(await unirBytes(otro, revisado))).toEqual([
      "B1",
      "R1",
      "R2",
    ]);
  });

  it("con todos los offsets de la tabla xref mal", async () => {
    const roto = pdfClasico(objetosDocumento([{ marca: "O1" }]), {
      offsetsRotos: true,
    });
    const bueno = pdfClasico(objetosDocumento([{ marca: "B1" }]));
    expect(await textos(await unirBytes(roto, bueno))).toEqual(["O1", "B1"]);
  });

  it("con /MediaBox, /Resources y /Rotate heredados de un nodo intermedio del árbol", async () => {
    const heredado = pdfClasico([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [4 0 R] /Count 1 /MediaBox [0 0 500 250] /Rotate 90 >>",
      FUENTE,
      "<< /Type /Pages /Parent 2 0 R /Kids [5 0 R] /Count 1 /Resources << /Font << /F1 3 0 R >> >> >>",
      "<< /Type /Page /Parent 4 0 R /Contents 6 0 R >>",
      contenido("H1"),
    ]);
    const otro = pdfClasico(objetosDocumento([{ marca: "B1" }]));
    await seVeIgualTrasUnir(heredado, otro);

    // En el resultado no hay árbol del que heredar: la página los lleva puestos.
    const salida = await PDFDocument.load(
      await (await unirBytes(heredado, otro)).arrayBuffer(),
    );
    const pagina = salida.getPage(0).node;
    expect(pagina.get(PDFName.of("MediaBox"))).toBeDefined();
    expect(pagina.get(PDFName.of("Resources"))).toBeDefined();
    expect(pagina.get(PDFName.of("Rotate"))?.toString()).toBe("90");
  });

  it("conserva el giro de cada página: propio, heredado y con valores raros", async () => {
    const girado = pdfClasico(
      objetosDocumento(
        [
          { marca: "G0" },
          { marca: "G90", extra: "/Rotate 90" },
          { marca: "G180", extra: "/Rotate 180" },
          { marca: "GHEREDADO" },
          { marca: "GNEGATIVO", extra: "/Rotate -90" },
          { marca: "G450", extra: "/Rotate 450" },
        ],
        "/Rotate 270",
      ),
    );
    const vista = await verConPdfjs(girado);
    expect(vista.map(({ giro }) => giro)).toEqual([270, 90, 180, 270, 270, 90]);
    await seVeIgualTrasUnir(
      girado,
      pdfClasico(objetosDocumento([{ marca: "B" }])),
    );
  });

  it("páginas de tamaños muy distintos, con CropBox, salen con su tamaño", async () => {
    const tamanos = pdfClasico(
      objetosDocumento([
        { marca: "A4", extra: "/MediaBox [0 0 595 842]" },
        { marca: "A3", extra: "/MediaBox [0 0 1191 842]" },
        { marca: "MINI", extra: "/MediaBox [0 0 3 3]" },
        { marca: "GIGANTE", extra: "/MediaBox [0 0 14400 14400]" },
        {
          marca: "RECORTADA",
          extra: "/MediaBox [0 0 600 800] /CropBox [50 50 550 750]",
        },
        { marca: "DESPLAZADA", extra: "/MediaBox [100 200 400 600]" },
      ]),
    );
    await seVeIgualTrasUnir(
      pdfClasico(objetosDocumento([{ marca: "B" }])),
      tamanos,
    );
  });

  it("varios niveles de árbol de páginas, en el orden del árbol", async () => {
    const profundo = pdfClasico([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [4 0 R 8 0 R] /Count 3 >>",
      FUENTE,
      "<< /Type /Pages /Parent 2 0 R /Kids [5 0 R 6 0 R] /Count 2 >>",
      "<< /Type /Page /Parent 4 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 9 0 R >>",
      "<< /Type /Page /Parent 4 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 10 0 R >>",
      "<< >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 11 0 R >>",
      contenido("P1"),
      contenido("P2"),
      contenido("P3"),
    ]);
    expect(
      await textos(
        await unirBytes(
          profundo,
          pdfClasico(objetosDocumento([{ marca: "B" }])),
        ),
      ),
    ).toEqual(["P1", "P2", "P3", "B"]);
  });

  it("mantiene las anotaciones de cada página (enlaces y widgets)", async () => {
    const documento = await PDFDocument.create();
    const pagina = documento.addPage([300, 400]);
    const formulario = documento.getForm();
    formulario
      .createTextField("nombre")
      .addToPage(pagina, { x: 10, y: 10, width: 100, height: 20 });
    formulario.createCheckBox("acepto").addToPage(pagina, { x: 10, y: 50 });
    const conFormulario = await documento.save();

    const { getDocument } = await import("pdfjs-dist/legacy/build/pdf.mjs");
    const tarea = getDocument({
      data: new Uint8Array(
        await (
          await unirBytes(
            conFormulario,
            pdfClasico(objetosDocumento([{ marca: "B" }])),
          )
        ).arrayBuffer(),
      ),
      verbosity: 0,
    });
    try {
      const salida = await tarea.promise;
      const anotaciones = await (await salida.getPage(1)).getAnnotations();
      expect(
        anotaciones.map(({ subtype, fieldName }) => `${subtype}:${fieldName}`),
      ).toEqual(["Widget:nombre", "Widget:acepto"]);
    } finally {
      await tarea.destroy();
    }
  });

  // FALLO: copyPages copia los widgets de la página, pero el resultado no
  // tiene /AcroForm en el catálogo. Los campos se ven pero dejan de ser un
  // formulario: no se pueden rellenar en la mayoría de lectores.
  it("un PDF con formulario sigue teniendo sus campos rellenables", async () => {
    const documento = await PDFDocument.create();
    const pagina = documento.addPage([300, 400]);
    const campo = documento.getForm().createTextField("nombre");
    campo.setText("valor de prueba");
    campo.addToPage(pagina, { x: 10, y: 10, width: 100, height: 20 });
    const conFormulario = await documento.save();

    const salida = await PDFDocument.load(
      await (
        await unirBytes(conFormulario, await pdfConAnchos([100]))
      ).arrayBuffer(),
    );
    expect(
      salida
        .getForm()
        .getFields()
        .map((campoSalida) => campoSalida.getName()),
    ).toEqual(["nombre"]);
  });

  it("el mismo archivo dos veces da sus páginas dos veces", async () => {
    const a = pdfClasico(objetosDocumento([{ marca: "A1" }, { marca: "A2" }]));
    const elegido = archivo(a, "repetido.pdf");
    const resultado = await ejecutarHerramienta(unir, [elegido, elegido], {});
    expect(await textos(resultado.datos)).toEqual(["A1", "A2", "A1", "A2"]);
  });
});

describe("unir PDF dañados o protegidos", () => {
  const VACIO = pdfClasico([
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [] /Count 0 >>",
  ]);

  it("un PDF con 0 páginas junto a otro no añade páginas en blanco", async () => {
    const bueno = pdfClasico(objetosDocumento([{ marca: "B1" }]));
    expect(await textos(await unirBytes(VACIO, bueno))).toEqual(["B1"]);
  });

  it("dos PDF con 0 páginas fallan en vez de inventar una página en blanco", async () => {
    expect(await codigoDeError(unirBytes(VACIO, VACIO))).toBe("desconocido");
  });

  it("un PDF cortado por el final (sin xref ni trailer) falla", async () => {
    const entero = await pdfConAnchos([100, 200, 300]);
    const cortado = entero.slice(0, Math.floor(entero.length * 0.95));
    expect(
      await codigoDeError(unirBytes(cortado, await pdfConAnchos([400]))),
    ).toBe("desconocido");
  });

  // FALLO: pdf-lib lee lo que puede y las páginas que no encuentra se saltan
  // sin error. Se descarga un PDF «unido» al que le faltan las del cortado.
  it("un PDF cortado a medias no se une en silencio sin sus páginas", async () => {
    const entero = await pdfConAnchos([100, 200, 300]);
    const otro = await pdfConAnchos([400]);
    for (const fraccion of [0.3, 0.6]) {
      const cortado = entero.slice(0, Math.floor(entero.length * fraccion));
      const resultado = await unirBytes(cortado, otro).then(
        async (datos) => (await verConPdfjs(datos)).length,
        (error: unknown) => error,
      );
      // O falla, o trae las 4 páginas; nunca 1.
      if (typeof resultado === "number") {
        expect(resultado).toBe(4);
      } else {
        expect(resultado).toBeInstanceOf(ErrorHerramienta);
      }
    }
  });

  // FALLO: una hoja del árbol sin /Type /Page no la reconoce pdf-lib y se
  // pierde sin avisar. pdf.js (y Acrobat) sí la enseñan.
  it("una página sin /Type /Page no se pierde al unir", async () => {
    const sinTipo = pdfClasico([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>",
      FUENTE,
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
      contenido("CON-TIPO"),
      "<< /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 7 0 R >>",
      contenido("SIN-TIPO"),
    ]);
    expect((await verConPdfjs(sinTipo)).map(({ texto }) => texto)).toEqual([
      "CON-TIPO",
      "SIN-TIPO",
    ]);
    const resultado = await unirBytes(
      sinTipo,
      pdfClasico(objetosDocumento([{ marca: "B" }])),
    ).then(textos, (error: unknown) => error);
    if (Array.isArray(resultado)) {
      expect(resultado).toEqual(["CON-TIPO", "SIN-TIPO", "B"]);
    } else {
      expect(resultado).toBeInstanceOf(ErrorHerramienta);
    }
  });

  // FALLO, mismo origen: una referencia a una página que no existe se ignora.
  it("si el árbol apunta a una página que no está, no se une en silencio con una menos", async () => {
    const huerfano = pdfClasico([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [4 0 R 99 0 R] /Count 2 >>",
      FUENTE,
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
      contenido("ESTA"),
    ]);
    expect(
      await codigoDeError(
        unirBytes(huerfano, pdfClasico(objetosDocumento([{ marca: "B" }]))),
      ),
    ).toBe("desconocido");
  });

  it("un árbol de páginas con un ciclo falla sin quedarse colgado", async () => {
    const ciclo = pdfClasico([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [3 0 R 2 0 R] /Count 2 >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
    ]);
    expect(
      await codigoDeError(unirBytes(ciclo, await pdfConAnchos([100]))),
    ).toBe("desconocido");
  });

  it("un árbol que repite nodos para aparentar billones de páginas se corta por el límite, y rápido", async () => {
    // 2^40 hojas que en realidad son la misma página. Si se contaran con
    // `getPageCount()` antes del recorrido con tope, pdf-lib crearía un objeto
    // por hoja y agotaría la memoria mucho antes de llegar a 40 niveles.
    const niveles = 40;
    const objetos: Objeto[] = ["<< /Type /Catalog /Pages 2 0 R >>"];
    for (let i = 0; i < niveles; i++) {
      objetos.push(
        `<< /Type /Pages /Kids [${i + 3} 0 R ${i + 3} 0 R] /Count ${2 ** (niveles - i)} >>`,
      );
    }
    objetos.push(
      `<< /Type /Page /Parent ${niveles + 1} 0 R /MediaBox [0 0 200 200] >>`,
    );
    expect(
      await codigoDeError(
        unirBytes(pdfClasico(objetos), await pdfConAnchos([1])),
      ),
    ).toBe("demasiadas-paginas");
  });

  it("basura con cabecera %PDF- falla con un error", async () => {
    const basura = bytes(`%PDF-1.7\n${"\x00\xff".repeat(2000)}`);
    expect(
      await codigoDeError(unirBytes(basura, await pdfConAnchos([100]))),
    ).toBe("desconocido");
  });

  it("cifrado solo con contraseña de propietario: falla, no devuelve páginas en blanco", async () => {
    const documento = await PDFDocument.create();
    documento.addPage([300, 300]);
    documento.encrypt({ ownerPassword: "propietario-de-prueba" });
    const cifrado = await documento.save();
    // Hasta la tarea 08 sale el error genérico (ver la decisión 0004).
    expect(
      await codigoDeError(unirBytes(cifrado, await pdfConAnchos([100]))),
    ).toBe("desconocido");
  });

  it("cifrado con contraseña para abrirlo falla con un error", async () => {
    const documento = await PDFDocument.create();
    documento.addPage([300, 300]);
    documento.encrypt({
      ownerPassword: "propietario-de-prueba",
      userPassword: "usuario-de-prueba",
    });
    const cifrado = await documento.save();
    expect(
      await codigoDeError(unirBytes(await pdfConAnchos([100]), cifrado)),
    ).toBe("desconocido");
  });
});

describe("límites de unir", () => {
  it.each([
    [249, "pasa"],
    [250, "pasa"],
    [251, "falla"],
  ] as const)(
    "250 + %i páginas: %s",
    async (segundo, esperado) => {
      const total = 250 + segundo;
      expect(unir.ficha.limites.paginasMaximas).toBe(500);
      const promesa = ejecutarHerramienta(
        unir,
        [await pdfDePaginas(250), await pdfDePaginas(segundo)],
        {},
      );
      if (esperado === "pasa") {
        const resultado = await promesa;
        expect(await verConPdfjs(resultado.datos)).toHaveLength(total);
      } else {
        expect(await codigoDeError(promesa)).toBe("demasiadas-paginas");
      }
    },
    30_000,
  );

  it("un solo PDF de 501 páginas falla aunque el otro tenga 0", async () => {
    const vacio = pdfClasico([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [] /Count 0 >>",
    ]);
    expect(
      await codigoDeError(
        ejecutarHerramienta(
          unir,
          [archivo(vacio), await pdfDePaginas(501)],
          {},
        ),
      ),
    ).toBe("demasiadas-paginas");
  }, 30_000);

  it("con 1 archivo falla con sin-archivos", async () => {
    expect(
      await codigoDeError(
        ejecutarHerramienta(unir, [await pdfDePaginas(1)], {}),
      ),
    ).toBe("sin-archivos");
  });

  it("con 20 archivos de 25 páginas (500 en total) une todo en orden", async () => {
    const archivos = await Promise.all(
      Array.from({ length: 20 }, async (_, i) =>
        archivo(await pdfConAnchos(Array(25).fill(100 + i))),
      ),
    );
    const resultado = await ejecutarHerramienta(unir, archivos, {});
    const vista = await verConPdfjs(resultado.datos);
    expect(vista).toHaveLength(500);
    const anchos = vista.map(({ caja }) => caja[2]);
    expect(anchos).toEqual(
      Array.from({ length: 20 }, (_, i) => Array(25).fill(100 + i)).flat(),
    );
  }, 60_000);

  it("con 20 archivos que suman 501 páginas falla", async () => {
    const archivos = await Promise.all(
      Array.from({ length: 20 }, (_, i) => pdfDePaginas(i === 19 ? 26 : 25)),
    );
    expect(await codigoDeError(ejecutarHerramienta(unir, archivos, {}))).toBe(
      "demasiadas-paginas",
    );
  }, 60_000);

  it("con 21 archivos falla con demasiados-archivos sin leerlos", async () => {
    const uno = await pdfDePaginas(1);
    expect(
      await codigoDeError(ejecutarHerramienta(unir, Array(21).fill(uno), {})),
    ).toBe("demasiados-archivos");
  });
});

// --- El worker ---------------------------------------------------------------

/** Worker de mentira que deja controlar cuándo y qué responde. */
class WorkerManual extends EventTarget {
  static instancias: WorkerManual[] = [];
  static fallarAlEnviar = false;
  terminado = false;
  peticion: PeticionUnion | null = null;
  transferidos: Transferable[] = [];

  constructor() {
    super();
    WorkerManual.instancias.push(this);
  }

  postMessage(peticion: PeticionUnion, transferir: Transferable[] = []) {
    if (WorkerManual.fallarAlEnviar) {
      throw new DOMException("No se puede clonar", "DataCloneError");
    }
    this.peticion = peticion;
    this.transferidos = transferir;
  }

  responder(respuesta: RespuestaUnion) {
    if (!this.terminado) {
      this.dispatchEvent(new MessageEvent("message", { data: respuesta }));
    }
  }

  terminate() {
    this.terminado = true;
  }
}

function usarWorkerManual() {
  WorkerManual.instancias = [];
  WorkerManual.fallarAlEnviar = false;
  vi.stubGlobal("Worker", WorkerManual);
}

async function dosPdf(): Promise<File[]> {
  return [
    archivo(await pdfConAnchos([100])),
    archivo(await pdfConAnchos([200])),
  ];
}

describe("unir en un worker: cancelar y fallos", () => {
  it("transfiere los archivos al worker en vez de copiarlos", async () => {
    usarWorkerManual();
    const controlador = new AbortController();
    const promesa = ejecutarHerramienta(
      unir,
      await dosPdf(),
      {},
      {
        senal: controlador.signal,
      },
    );
    await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
    const [worker] = WorkerManual.instancias;
    expect(worker.peticion?.entradas).toHaveLength(2);
    expect(worker.transferidos).toEqual(worker.peticion?.entradas);
    expect(worker.peticion?.paginasMaximas).toBe(500);
    controlador.abort();
    await promesa.catch(() => undefined);
  });

  it("cancelar a medias termina el worker", async () => {
    usarWorkerManual();
    const controlador = new AbortController();
    const avisos: number[] = [];
    const promesa = ejecutarHerramienta(
      unir,
      await dosPdf(),
      {},
      {
        senal: controlador.signal,
        avisarProgreso: (fraccion) => avisos.push(fraccion),
      },
    );
    await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
    const [worker] = WorkerManual.instancias;
    worker.responder({ tipo: "progreso", fraccion: 1 / 3 });
    controlador.abort();
    expect(await codigoDeError(promesa)).toBe("cancelado");
    expect(worker.terminado).toBe(true);
    expect(avisos).toEqual([1 / 3]);
  });

  it("con la señal ya abortada no llega a crear el worker", async () => {
    usarWorkerManual();
    const controlador = new AbortController();
    controlador.abort();
    expect(
      await codigoDeError(
        ejecutarHerramienta(
          unir,
          await dosPdf(),
          {},
          {
            senal: controlador.signal,
          },
        ),
      ),
    ).toBe("cancelado");
    expect(WorkerManual.instancias).toHaveLength(0);
  });

  it("un messageerror (respuesta que no se puede leer) da error y termina el worker", async () => {
    usarWorkerManual();
    const promesa = ejecutarHerramienta(unir, await dosPdf(), {});
    await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
    const [worker] = WorkerManual.instancias;
    worker.dispatchEvent(new MessageEvent("messageerror"));
    expect(await codigoDeError(promesa)).toBe("desconocido");
    expect(worker.terminado).toBe(true);
  });

  it("un código de error del worker llega tal cual y el worker se termina", async () => {
    usarWorkerManual();
    const promesa = ejecutarHerramienta(unir, await dosPdf(), {});
    await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
    const [worker] = WorkerManual.instancias;
    worker.responder({ tipo: "error", codigo: "demasiadas-paginas" });
    expect(await codigoDeError(promesa)).toBe("demasiadas-paginas");
    expect(worker.terminado).toBe(true);
  });

  it("cancelar después de terminar no hace nada", async () => {
    usarWorkerManual();
    const controlador = new AbortController();
    const promesa = ejecutarHerramienta(
      unir,
      await dosPdf(),
      {},
      {
        senal: controlador.signal,
      },
    );
    await vi.waitFor(() => expect(WorkerManual.instancias).toHaveLength(1));
    const [worker] = WorkerManual.instancias;
    worker.responder({
      tipo: "resultado",
      datos: new Uint8Array(await pdfConAnchos([100])),
    });
    const resultado = await promesa;
    expect(resultado.nombre).toBe("unido.pdf");
    controlador.abort();
    expect(worker.terminado).toBe(true);
  });

  // FALLO (menor): si `postMessage` lanza (DataCloneError, p. ej. con un
  // ArrayBuffer ya transferido), la promesa se rechaza, pero el worker recién
  // creado no se termina y el escuchador de la señal se queda puesto.
  it("si no se puede enviar el trabajo al worker, se termina el worker", async () => {
    usarWorkerManual();
    WorkerManual.fallarAlEnviar = true;
    expect(
      await codigoDeError(ejecutarHerramienta(unir, await dosPdf(), {})),
    ).toBe("desconocido");
    expect(WorkerManual.instancias[0].terminado).toBe(true);
  });
});

describe("el módulo del worker", () => {
  /** Simula el ámbito global de un worker y carga `worker.ts` en él. */
  async function cargarWorker() {
    const enviados: { respuesta: RespuestaUnion; transfer: Transferable[] }[] =
      [];
    const ambito = Object.assign(new EventTarget(), {
      postMessage(
        respuesta: RespuestaUnion,
        { transfer = [] }: StructuredSerializeOptions = {},
      ) {
        enviados.push({ respuesta, transfer });
      },
    });
    vi.stubGlobal("self", ambito);
    vi.resetModules();
    await import("./worker");
    const pedir = async (peticion: PeticionUnion) => {
      ambito.dispatchEvent(new MessageEvent("message", { data: peticion }));
      const antes = enviados.length;
      await vi.waitFor(() =>
        expect(
          enviados
            .slice(antes)
            .some(({ respuesta }) => respuesta.tipo !== "progreso"),
        ).toBe(true),
      );
    };
    return { enviados, pedir };
  }

  it("responde con progreso y el PDF, y transfiere el resultado", async () => {
    const { enviados, pedir } = await cargarWorker();
    await pedir({
      entradas: [
        (await pdfConAnchos([100])).slice().buffer,
        (await pdfConAnchos([200, 300])).slice().buffer,
      ],
      paginasMaximas: 500,
    });
    const final = enviados.at(-1);
    expect(final?.respuesta.tipo).toBe("resultado");
    if (final?.respuesta.tipo !== "resultado") {
      return;
    }
    expect(final.transfer).toEqual([final.respuesta.datos.buffer]);
    const vista = await verConPdfjs(final.respuesta.datos);
    expect(vista.map(({ caja }) => caja[2])).toEqual([100, 200, 300]);
    const progresos = enviados
      .slice(0, -1)
      .map(({ respuesta }) => respuesta.tipo);
    expect(progresos.length).toBeGreaterThan(0);
    expect(new Set(progresos)).toEqual(new Set(["progreso"]));
  });

  it("si falla, solo manda el código: ni mensaje ni contenido del archivo", async () => {
    const { enviados, pedir } = await cargarWorker();
    await pedir({
      entradas: [
        bytes("%PDF-1.7\nCONTENIDO-SECRETO-DE-PRUEBA\n").buffer,
        (await pdfConAnchos([100])).slice().buffer,
      ],
      paginasMaximas: 500,
    });
    const final = enviados.at(-1);
    expect(final?.respuesta).toEqual({ tipo: "error", codigo: "desconocido" });
    expect(JSON.stringify(enviados)).not.toContain("SECRETO");
  });
});
