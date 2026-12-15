import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  blobZip,
  crearZip,
  deflate,
  type EntradaZip,
  JPEG,
  PNG,
} from "../pruebas/zip-de-prueba";
import {
  crc32,
  ErrorLectura,
  leerResultado,
  leerZip,
  NOMBRE_MD,
  RUTA_IMAGEN,
  TOPES,
} from "./leer-resultado";

/**
 * `.zip` hostiles o raros para el lector de la vista previa. Lo que importa:
 * que nunca devuelva un nombre o un contenido que no sean los del servidor,
 * que falle siempre con `ErrorLectura` (no con un `RangeError` a medias) y que
 * no se quede colgado ni reserve más memoria que los topes.
 */

const CARPETA = "imagenes-abc123";
const IMAGEN = `${CARPETA}/imagen-001.png`;
const MD = `# Título\n\n![](${IMAGEN})\n`;
const codificar = (texto: string) => new TextEncoder().encode(texto);

async function leer(entradas: EntradaZip[], opciones = {}) {
  return leerZip(blobZip(await crearZip(entradas, opciones)));
}

async function rechazaBytes(bytes: Uint8Array) {
  await expect(leerZip(blobZip(bytes))).rejects.toBeInstanceOf(ErrorLectura);
}

async function rechaza(entradas: EntradaZip[], opciones = {}) {
  await rechazaBytes(await crearZip(entradas, opciones));
}

/** El `.zip` normal de estas pruebas: el `.md` con deflate y dos imágenes. */
function zipNormal() {
  return crearZip([
    { nombre: IMAGEN, datos: PNG },
    { nombre: `${CARPETA}/imagen-002.jpg`, datos: JPEG },
    { nombre: NOMBRE_MD, datos: MD, metodo: 8 },
  ]);
}

/** Le pone un comentario al `.zip` (el de `crearZip` acaba en el fin, sin comentario). */
function conComentario(zip: Uint8Array, comentario: Uint8Array): Uint8Array {
  const salida = new Uint8Array(zip.byteLength + comentario.byteLength);
  salida.set(zip);
  salida.set(comentario, zip.byteLength);
  new DataView(salida.buffer).setUint16(
    zip.byteLength - 2,
    comentario.byteLength,
    true,
  );
  return salida;
}

/** Un fin del directorio central de mentira, con los campos que se le pasen. */
function finFalso(campos: {
  total?: number;
  tamano?: number;
  inicio?: number;
  comentario?: number;
}): Uint8Array {
  const fin = new Uint8Array(22);
  const vista = new DataView(fin.buffer);
  vista.setUint32(0, 0x06054b50, true);
  vista.setUint16(8, campos.total ?? 1, true);
  vista.setUint16(10, campos.total ?? 1, true);
  vista.setUint32(12, campos.tamano ?? 46, true);
  vista.setUint32(16, campos.inicio ?? 0, true);
  vista.setUint16(20, campos.comentario ?? 0, true);
  return fin;
}

// --- Un .zip escrito byte a byte, con las entradas centrales donde se quiera ---

interface Local {
  readonly nombre: string;
  readonly datos: Uint8Array;
  readonly extra?: Uint8Array;
}

interface Central {
  readonly nombre: string;
  readonly local: number;
  readonly crc: number;
  readonly tamano: number;
}

function cabeceraLocal({ nombre, datos, extra }: Local): Uint8Array {
  const n = codificar(nombre);
  const e = extra ?? new Uint8Array();
  const b = new Uint8Array(30 + n.byteLength + e.byteLength + datos.byteLength);
  const v = new DataView(b.buffer);
  v.setUint32(0, 0x04034b50, true);
  v.setUint16(4, 20, true);
  v.setUint32(14, crc32(datos), true);
  v.setUint32(18, datos.byteLength, true);
  v.setUint32(22, datos.byteLength, true);
  v.setUint16(26, n.byteLength, true);
  v.setUint16(28, e.byteLength, true);
  b.set(n, 30);
  b.set(e, 30 + n.byteLength);
  b.set(datos, 30 + n.byteLength + e.byteLength);
  return b;
}

/** `cuerpo` (cabeceras locales y datos, tal cual) y un directorio central a medida. */
function zipCrudo(cuerpo: Uint8Array, centrales: readonly Central[]) {
  const partes: Uint8Array[] = [];
  for (const c of centrales) {
    const n = codificar(c.nombre);
    const b = new Uint8Array(46 + n.byteLength);
    const v = new DataView(b.buffer);
    v.setUint32(0, 0x02014b50, true);
    v.setUint16(4, 20, true);
    v.setUint16(6, 20, true);
    v.setUint32(16, c.crc, true);
    v.setUint32(20, c.tamano, true);
    v.setUint32(24, c.tamano, true);
    v.setUint16(28, n.byteLength, true);
    v.setUint32(42, c.local >>> 0, true);
    b.set(n, 46);
    partes.push(b);
  }
  const tamano = partes.reduce((suma, p) => suma + p.byteLength, 0);
  const fin = finFalso({
    total: centrales.length,
    tamano,
    inicio: cuerpo.byteLength,
  });
  const salida = new Uint8Array(cuerpo.byteLength + tamano + 22);
  salida.set(cuerpo);
  let i = cuerpo.byteLength;
  for (const p of partes) {
    salida.set(p, i);
    i += p.byteLength;
  }
  salida.set(fin, i);
  return salida;
}

function unir(...partes: Uint8Array[]): Uint8Array {
  const salida = new Uint8Array(partes.reduce((s, p) => s + p.byteLength, 0));
  let i = 0;
  for (const p of partes) {
    salida.set(p, i);
    i += p.byteLength;
  }
  return salida;
}

/** Generador repetible (mulberry32): las mutaciones son siempre las mismas. */
function aleatorio(semilla: number) {
  let estado = semilla >>> 0;
  return () => {
    estado = (estado + 0x6d2b79f5) >>> 0;
    let t = estado;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Lo que devuelva, si devuelve algo, solo puede ser lo que escribe el servidor. */
async function soloLoDelServidor(bytes: Uint8Array): Promise<string> {
  try {
    const contenido = await leerZip(blobZip(bytes));
    for (const [ruta, imagen] of contenido.imagenes) {
      expect(ruta).toMatch(RUTA_IMAGEN);
      expect(["image/png", "image/jpeg"]).toContain(imagen.type);
    }
    expect(typeof contenido.markdown).toBe("string");
    return "leido";
  } catch (error) {
    // Cualquier otro error sería un fallo a medias del lector.
    expect(error).toBeInstanceOf(ErrorLectura);
    return "rechazado";
  }
}

describe("leerZip: el fin del directorio central", () => {
  it("lee un .zip con un comentario al final", async () => {
    const zip = conComentario(await zipNormal(), codificar("comentario"));
    const contenido = await leerZip(blobZip(zip));
    expect(contenido.markdown).toBe(MD);
    expect(contenido.imagenes.size).toBe(2);
  });

  it("un comentario con un fin falso dentro no confunde la lectura", async () => {
    // El fin falso dice que lo que le sigue es su comentario, así que cuadra
    // con el tamaño del archivo; apunta a un directorio que no existe.
    const falso = finFalso({ total: 1, tamano: 10, inicio: 5, comentario: 0 });
    const zip = conComentario(await zipNormal(), falso);
    expect(await soloLoDelServidor(zip)).toBe("rechazado");
  });

  it("una firma de fin dentro de una imagen no confunde la lectura", async () => {
    const imagen = unir(PNG, finFalso({}), finFalso({ total: 0xffff }));
    const contenido = await leer([
      { nombre: IMAGEN, datos: imagen },
      { nombre: NOMBRE_MD, datos: MD, metodo: 8 },
    ]);
    expect(contenido.markdown).toBe(MD);
    const leida = contenido.imagenes.get(IMAGEN);
    expect(new Uint8Array((await leida?.arrayBuffer()) ?? [])).toEqual(imagen);
  });

  it("una firma de fin al final del .md (la última entrada) no confunde la lectura", async () => {
    const md = `${MD}PK\u0005\u0006`;
    const contenido = await leer([{ nombre: NOMBRE_MD, datos: md }]);
    expect(contenido.markdown).toBe(md);
  });

  it("rechaza un .zip vacío (solo el fin del directorio central)", async () => {
    await rechaza([]);
  });

  it("rechaza 21 bytes y 22 bytes que no son un fin", async () => {
    await rechazaBytes(new Uint8Array(21));
    await rechazaBytes(new Uint8Array(22));
  });

  it("rechaza dos .zip pegados uno detrás de otro", async () => {
    const primero = await crearZip([{ nombre: NOMBRE_MD, datos: "uno" }]);
    const segundo = await crearZip([{ nombre: NOMBRE_MD, datos: "dos" }]);
    await rechazaBytes(unir(primero, segundo));
  });

  it("rechaza un fin que dice que no hay entradas cuando las hay", async () => {
    await rechaza([{ nombre: NOMBRE_MD, datos: MD }], { total: 0 });
  });

  it("rechaza un .zip que pasa del tope sin leerlo", async () => {
    const grande = new Blob([new Uint8Array(TOPES.bytesTotal + 1)], {
      type: "application/zip",
    });
    await expect(leerZip(grande)).rejects.toBeInstanceOf(ErrorLectura);
  });
});

describe("leerZip: entradas que se solapan o apuntan fuera", () => {
  it("rechaza dos entradas que comparten los mismos datos", async () => {
    // La cabecera local de la imagen va escondida al final del bloque extra de
    // la del .md: las dos acaban justo donde empiezan los mismos datos.
    const datos = codificar(MD);
    const localImagen = cabeceraLocal({ nombre: IMAGEN, datos }).subarray(
      0,
      30 + IMAGEN.length,
    );
    const extra = unir(new Uint8Array([0x99, 0x99, 0, 0]), localImagen);
    const cuerpo = cabeceraLocal({ nombre: NOMBRE_MD, datos, extra });
    const zip = zipCrudo(cuerpo, [
      { nombre: NOMBRE_MD, local: 0, crc: crc32(datos), tamano: datos.length },
      {
        nombre: IMAGEN,
        local: 30 + NOMBRE_MD.length + 4,
        crc: crc32(datos),
        tamano: datos.length,
      },
    ]);
    await rechazaBytes(zip);
  });

  it("rechaza dos entradas centrales que apuntan a la misma cabecera local", async () => {
    const datos = codificar(MD);
    const cuerpo = cabeceraLocal({ nombre: NOMBRE_MD, datos });
    const zip = zipCrudo(cuerpo, [
      { nombre: NOMBRE_MD, local: 0, crc: crc32(datos), tamano: datos.length },
      { nombre: IMAGEN, local: 0, crc: crc32(datos), tamano: datos.length },
    ]);
    await rechazaBytes(zip);
  });

  it("rechaza una cabecera local con otro nombre que la central", async () => {
    const datos = PNG;
    const cuerpo = unir(
      cabeceraLocal({ nombre: "../../fuera.png", datos }),
      cabeceraLocal({ nombre: NOMBRE_MD, datos: codificar(MD) }),
    );
    const zip = zipCrudo(cuerpo, [
      { nombre: IMAGEN, local: 0, crc: crc32(datos), tamano: datos.length },
      {
        nombre: NOMBRE_MD,
        local: 30 + "../../fuera.png".length + datos.length,
        crc: crc32(codificar(MD)),
        tamano: MD.length,
      },
    ]);
    await rechazaBytes(zip);
  });

  it.each([
    ["dentro del directorio central", (cuerpo: number) => cuerpo],
    ["en el fin del directorio central", (cuerpo: number) => cuerpo + 46 + 12],
    ["más allá del archivo", () => 10_000_000],
    ["en el último uint32 posible", () => 0xfffffffe],
    ["a mitad de la cabecera local", () => 3],
  ])("rechaza una cabecera local %s", async (_, donde) => {
    const datos = codificar(MD);
    const cuerpo = cabeceraLocal({ nombre: NOMBRE_MD, datos });
    const zip = zipCrudo(cuerpo, [
      {
        nombre: NOMBRE_MD,
        local: donde(cuerpo.byteLength),
        crc: crc32(datos),
        tamano: datos.length,
      },
    ]);
    expect(await soloLoDelServidor(zip)).toBe("rechazado");
  });

  it("rechaza unos datos que se meten en la cabecera local de la siguiente entrada", async () => {
    const md = codificar(MD);
    const cuerpo = unir(
      cabeceraLocal({ nombre: NOMBRE_MD, datos: md }),
      cabeceraLocal({ nombre: IMAGEN, datos: PNG }),
    );
    const zip = zipCrudo(cuerpo, [
      // El .md dice ocupar también la cabecera y los datos de la imagen.
      {
        nombre: NOMBRE_MD,
        local: 0,
        crc: crc32(cuerpo.subarray(30 + NOMBRE_MD.length)),
        tamano: cuerpo.byteLength - 30 - NOMBRE_MD.length,
      },
      {
        nombre: IMAGEN,
        local: 30 + NOMBRE_MD.length + md.length,
        crc: crc32(PNG),
        tamano: PNG.length,
      },
    ]);
    await rechazaBytes(zip);
  });
});

describe("leerZip: tamaños que mienten y datos rotos", () => {
  it("para en cuanto una bomba deflate pasa de lo declarado", async () => {
    // 64 MiB de ceros comprimidos en unos KiB, declarados como 100 bytes.
    const ceros = new Uint8Array(64 * 1024 * 1024);
    const comprimido = await deflate(ceros);
    const cuerpo = unir(
      new Uint8Array(30 + NOMBRE_MD.length),
      comprimido,
      cabeceraLocal({ nombre: IMAGEN, datos: PNG }),
    );
    const v = new DataView(cuerpo.buffer);
    v.setUint32(0, 0x04034b50, true);
    v.setUint16(8, 8, true);
    v.setUint16(26, NOMBRE_MD.length, true);
    cuerpo.set(codificar(NOMBRE_MD), 30);
    const zip = zipCrudo(cuerpo, [
      {
        nombre: NOMBRE_MD,
        local: 0,
        crc: 0,
        tamano: comprimido.byteLength,
      },
      {
        nombre: IMAGEN,
        local: 30 + NOMBRE_MD.length + comprimido.byteLength,
        crc: crc32(PNG),
        tamano: PNG.length,
      },
    ]);
    // `zipCrudo` escribe método 0 en la central: se cambia a deflate y se
    // declara un tamaño descomprimido de 100 bytes.
    const central = cuerpo.byteLength;
    const vz = new DataView(zip.buffer);
    vz.setUint16(central + 10, 8, true);
    vz.setUint32(central + 24, 100, true);
    const inicio = performance.now();
    await rechazaBytes(zip);
    expect(performance.now() - inicio).toBeLessThan(2000);
  });

  it("para en el tope del .md con una bomba declarada en el tope justo", async () => {
    const ceros = new Uint8Array(TOPES.bytesMarkdown + 1024);
    await rechaza([
      {
        nombre: NOMBRE_MD,
        datos: ceros,
        metodo: 8,
        descomprimido: TOPES.bytesMarkdown,
      },
    ]);
  });

  it("acepta un .md de justo el tope", async () => {
    const md = "a".repeat(TOPES.bytesMarkdown);
    const contenido = await leer([{ nombre: NOMBRE_MD, datos: md, metodo: 8 }]);
    expect(contenido.markdown.length).toBe(TOPES.bytesMarkdown);
  });

  it("rechaza un deflate cortado por la mitad", async () => {
    const datos = codificar(`${MD}${"texto variado 123 ".repeat(500)}`);
    const comprimido = await deflate(datos);
    const mitad = comprimido.subarray(0, comprimido.byteLength >> 1);
    const cuerpo = unir(new Uint8Array(30 + NOMBRE_MD.length), mitad);
    const v = new DataView(cuerpo.buffer);
    v.setUint32(0, 0x04034b50, true);
    v.setUint16(8, 8, true);
    v.setUint16(26, NOMBRE_MD.length, true);
    cuerpo.set(codificar(NOMBRE_MD), 30);
    const zip = zipCrudo(cuerpo, [
      { nombre: NOMBRE_MD, local: 0, crc: crc32(datos), tamano: mitad.length },
    ]);
    const vz = new DataView(zip.buffer);
    vz.setUint16(cuerpo.byteLength + 10, 8, true);
    vz.setUint32(cuerpo.byteLength + 24, datos.byteLength, true);
    await rechazaBytes(zip);
  });

  it("rechaza un deflate que no es deflate", async () => {
    await rechaza([
      {
        nombre: NOMBRE_MD,
        datos: MD,
        metodo: 8,
        comprimido: 4,
      },
    ]);
  });

  it("rechaza una imagen con un CRC-32 que no cuadra", async () => {
    await rechaza([
      { nombre: NOMBRE_MD, datos: MD, metodo: 8 },
      { nombre: IMAGEN, datos: PNG, crc: crc32(PNG) ^ 1 },
    ]);
  });

  it("rechaza una imagen guardada que declara más bytes de los que hay", async () => {
    await rechaza([
      { nombre: IMAGEN, datos: PNG, comprimido: 1000, descomprimido: 1000 },
      { nombre: NOMBRE_MD, datos: MD },
    ]);
  });

  it("rechaza una cabecera local con otro método que la central", async () => {
    const zip = await crearZip([{ nombre: NOMBRE_MD, datos: MD }]);
    new DataView(zip.buffer).setUint16(8, 8, true); // Método en la cabecera local.
    await rechazaBytes(zip);
  });

  it("rechaza una cabecera local cifrada aunque la central no lo diga", async () => {
    const zip = await crearZip([{ nombre: NOMBRE_MD, datos: MD }]);
    new DataView(zip.buffer).setUint16(6, 1, true); // Bits de la cabecera local.
    await rechazaBytes(zip);
  });

  it("rechaza el cifrado del directorio central (bit 13)", async () => {
    await rechaza([{ nombre: NOMBRE_MD, datos: MD, bits: 0x2000 }]);
  });

  it("rechaza zip64 en la cabecera local aunque no esté en la central", async () => {
    const zip = await crearZip([
      {
        nombre: NOMBRE_MD,
        datos: MD,
        extra: new Uint8Array([0x99, 0x99, 0, 0]),
      },
    ]);
    // Cambia solo el id del bloque extra de la cabecera local a 0x0001.
    new DataView(zip.buffer).setUint16(30 + NOMBRE_MD.length, 1, true);
    await rechazaBytes(zip);
  });
});

describe("leerZip: nombres", () => {
  it.each([
    `${CARPETA}\\imagen-001.png`,
    `${CARPETA}/imagen-001.png\n`,
    `${CARPETA}/imagen-001.png\u0000`,
    `${CARPETA}/imagen-001.png/`,
    `${CARPETA}/imagen-001.png.exe`,
    `${CARPETA}/imagen-001.Png`,
    `${CARPETA}//imagen-001.png`,
    `${CARPETA}/sub/imagen-001.png`,
    `${CARPETA}/./imagen-001.png`,
    `./${CARPETA}/imagen-001.png`,
    `${CARPETA}/imagen-\uff10\uff10\uff11.png`,
    `${CARPETA}/imagen-001.png `,
    " documento.md",
    "documento.md ",
    "documento.md\u0000",
    "documento.md/",
    "./documento.md",
    "documento.MD",
    "DOCUMENTO.md",
    "imagenes-abc/imagen-001.png",
    "imagenes-/imagen-001.png",
    "imagenes-abc_23/imagen-001.png",
    "imagenes-abc-23/imagen-001.png",
    "imagenes-ñbc123/imagen-001.png",
    "C:/documento.md",
    "C:\\documento.md",
    "..\\documento.md",
    "",
  ])("rechaza el nombre %j", async (nombre) => {
    await rechaza([
      { nombre: NOMBRE_MD, datos: MD },
      { nombre, datos: PNG },
    ]);
  });

  it("rechaza un nombre que no es UTF-8", async () => {
    const zip = await crearZip([
      { nombre: NOMBRE_MD, datos: MD },
      { nombre: "imagenes-abc123/imagen-00X.png", datos: PNG },
    ]);
    // Cambia la «X» por 0xff en la cabecera local y en la central.
    for (let i = 0; i < zip.byteLength; i++) {
      if (zip[i] === 0x58) {
        zip[i] = 0xff;
      }
    }
    await rechazaBytes(zip);
  });

  it("rechaza documento.md repetido con otro método", async () => {
    await rechaza([
      { nombre: NOMBRE_MD, datos: MD },
      { nombre: NOMBRE_MD, datos: MD, metodo: 8 },
    ]);
  });

  it("rechaza una imagen repetida", async () => {
    await rechaza([
      { nombre: NOMBRE_MD, datos: MD },
      { nombre: IMAGEN, datos: PNG },
      { nombre: IMAGEN, datos: JPEG },
    ]);
  });

  it("rechaza más de 200 imágenes también sin documento.md", async () => {
    const imagenes = Array.from({ length: TOPES.imagenes + 1 }, (_, i) => ({
      nombre: `${CARPETA}/imagen-${String(i + 1).padStart(3, "0")}.png`,
      datos: PNG,
    }));
    await rechaza(imagenes);
  });

  it("rechaza 999 imágenes sin descomprimir ninguna", async () => {
    const imagenes = Array.from({ length: 999 }, (_, i) => ({
      nombre: `${CARPETA}/imagen-${String(i + 1).padStart(3, "0")}.png`,
      datos: PNG,
      crc: 0,
    }));
    await rechaza([{ nombre: NOMBRE_MD, datos: MD }, ...imagenes]);
  });

  it("el .md tal cual con bytes que no son UTF-8 se lee con «�»", async () => {
    const contenido = await leerResultado(
      new Blob([new Uint8Array([0x23, 0x20, 0xff, 0xfe, 0x0a])], {
        type: "text/markdown",
      }),
    );
    expect(contenido.markdown).toBe("# \ufffd\ufffd\n");
  });

  it("acepta un .md tal cual de justo el tope y rechaza un byte más", async () => {
    const justo = new Blob([new Uint8Array(TOPES.bytesMarkdown).fill(0x61)], {
      type: "text/markdown",
    });
    expect((await leerResultado(justo)).markdown.length).toBe(
      TOPES.bytesMarkdown,
    );
    const mas = new Blob([new Uint8Array(TOPES.bytesMarkdown + 1)], {
      type: "text/markdown",
    });
    await expect(leerResultado(mas)).rejects.toBeInstanceOf(ErrorLectura);
  });

  it.each(["", "application/octet-stream", "text/markdown;charset=utf-8"])(
    "rechaza un resultado de tipo %j",
    async (tipo) => {
      await expect(
        leerResultado(new Blob(["# x\n"], { type: tipo })),
      ).rejects.toBeInstanceOf(ErrorLectura);
    },
  );
});

describe("leerZip: .zip estropeados al azar", () => {
  it("cada prefijo de un .zip se rechaza con ErrorLectura", async () => {
    const zip = await zipNormal();
    for (let largo = 0; largo < zip.byteLength; largo++) {
      expect(await soloLoDelServidor(zip.subarray(0, largo)), `${largo}`).toBe(
        "rechazado",
      );
    }
  });

  it("con bytes cambiados al azar, o se rechaza o solo da lo del servidor", async () => {
    const original = await zipNormal();
    const azar = aleatorio(13);
    const resultados = { leido: 0, rechazado: 0 };
    for (let vuelta = 0; vuelta < 600; vuelta++) {
      const zip = original.slice();
      const cambios = 1 + Math.floor(azar() * 3);
      for (let c = 0; c < cambios; c++) {
        zip[Math.floor(azar() * zip.byteLength)] = Math.floor(azar() * 256);
      }
      const resultado = await soloLoDelServidor(zip);
      resultados[resultado as keyof typeof resultados] += 1;
    }
    expect(resultados.rechazado).toBeGreaterThan(0);
  });
});

describe("leerZip y el servidor dicen lo mismo", () => {
  const RAPIDO_PY = join(
    import.meta.dirname,
    "../../../../api/src/navaja_api/herramientas/pdf_a_markdown/rapido.py",
  );
  const rapido = readFileSync(RAPIDO_PY, "utf8");

  it("los topes son los del servidor", () => {
    expect(rapido).toContain(`MAXIMO_IMAGENES = ${TOPES.imagenes}\n`);
    expect(TOPES.bytesMarkdown).toBe(16 * 1024 * 1024);
    expect(rapido).toContain("MAXIMO_BYTES_MARKDOWN = 16 * MIB\n");
    expect(TOPES.bytesTotal).toBe(50 * 1024 * 1024);
    expect(rapido).toContain("MAXIMO_BYTES_RESULTADO = 50 * MIB\n");
  });

  it("la regla de las rutas es la del id del servidor", () => {
    expect(rapido).toContain('PREFIJO_IMAGENES = "imagenes-"\n');
    expect(rapido).toContain(
      '_ALFABETO_ID = "abcdefghijklmnopqrstuvwxyz0123456789"\n',
    );
    expect(rapido).toContain("_LONGITUD_ID = 6\n");
    expect(rapido).toContain(
      'ruta = f"{self.carpeta}/imagen-{self.cantidad:03d}.{extension}"',
    );
    expect(rapido).toContain('NOMBRE_MD = "documento.md"\n');
    expect(RUTA_IMAGEN.source).toBe(
      "^imagenes-[a-z0-9]{6}\\/imagen-\\d{3}\\.(png|jpg)$",
    );
  });
});
