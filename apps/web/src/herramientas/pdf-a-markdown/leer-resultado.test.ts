import { describe, expect, it } from "vitest";
import {
  blobZip,
  crearZip,
  type EntradaZip,
  JPEG,
  PNG,
} from "../pruebas/zip-de-prueba";
import {
  crc32,
  ErrorLectura,
  leerResultado,
  leerZip,
  TOPES,
} from "./leer-resultado";

const CARPETA = "imagenes-abc123";
const MD = "# Título\n\n![](imagenes-abc123/imagen-001.png)\n";

async function leer(entradas: EntradaZip[], opciones = {}) {
  return leerZip(blobZip(await crearZip(entradas, opciones)));
}

async function rechaza(entradas: EntradaZip[], opciones = {}) {
  await expect(leer(entradas, opciones)).rejects.toBeInstanceOf(ErrorLectura);
}

describe("crc32", () => {
  it("da el valor de referencia", () => {
    expect(crc32(new TextEncoder().encode("123456789"))).toBe(0xcbf43926);
  });
});

describe("leerResultado", () => {
  it("lee un .md tal cual, sin imágenes", async () => {
    const contenido = await leerResultado(
      new Blob(["# Hola ñ\n"], { type: "text/markdown" }),
    );
    expect(contenido.markdown).toBe("# Hola ñ\n");
    expect(contenido.imagenes.size).toBe(0);
  });

  it("rechaza un tipo que no es ni .md ni .zip", async () => {
    await expect(
      leerResultado(new Blob(["x"], { type: "text/html" })),
    ).rejects.toBeInstanceOf(ErrorLectura);
  });
});

describe("leerZip", () => {
  it("lee el .md con deflate y las imágenes guardadas, con su tipo", async () => {
    const contenido = await leer([
      { nombre: `${CARPETA}/imagen-001.png`, datos: PNG },
      { nombre: `${CARPETA}/imagen-002.jpg`, datos: JPEG },
      { nombre: "documento.md", datos: MD, metodo: 8 },
    ]);
    expect(contenido.markdown).toBe(MD);
    expect([...contenido.imagenes.keys()]).toEqual([
      `${CARPETA}/imagen-001.png`,
      `${CARPETA}/imagen-002.jpg`,
    ]);
    const png = contenido.imagenes.get(`${CARPETA}/imagen-001.png`);
    const jpeg = contenido.imagenes.get(`${CARPETA}/imagen-002.jpg`);
    expect(png?.type).toBe("image/png");
    expect(jpeg?.type).toBe("image/jpeg");
    expect(new Uint8Array((await png?.arrayBuffer()) ?? [])).toEqual(PNG);
  });

  it("lee también el .md guardado y las imágenes con deflate", async () => {
    const contenido = await leer([
      { nombre: "documento.md", datos: MD },
      { nombre: `${CARPETA}/imagen-001.png`, datos: PNG, metodo: 8 },
    ]);
    expect(contenido.markdown).toBe(MD);
    expect(contenido.imagenes.size).toBe(1);
  });

  it.each([
    "imagenes/imagen-001.png",
    "imagenes-ABC123/imagen-001.png",
    "imagenes-abc12/imagen-001.png",
    "imagenes-abc123/imagen-1.png",
    "imagenes-abc123/imagen-001.gif",
    "imagenes-abc123/../documento.md",
    "../documento.md",
    "/documento.md",
    "imagenes-abc123/",
    "otro.md",
    "Documento.md",
  ])("rechaza el nombre %s", async (nombre) => {
    await rechaza([
      { nombre: "documento.md", datos: MD },
      { nombre, datos: PNG },
    ]);
  });

  it("rechaza un .zip sin documento.md", async () => {
    await rechaza([{ nombre: `${CARPETA}/imagen-001.png`, datos: PNG }]);
  });

  it("rechaza entradas repetidas", async () => {
    await rechaza([
      { nombre: "documento.md", datos: MD },
      { nombre: "documento.md", datos: "otro" },
    ]);
  });

  it("rechaza un CRC-32 que no cuadra, guardado y con deflate", async () => {
    await rechaza([{ nombre: "documento.md", datos: MD, crc: 1 }]);
    await rechaza([{ nombre: "documento.md", datos: MD, metodo: 8, crc: 1 }]);
  });

  it("rechaza tamaños que no cuadran", async () => {
    // Guardado con tamaños distintos.
    await rechaza([{ nombre: "documento.md", datos: MD, descomprimido: 999 }]);
    // Deflate que da más de lo declarado (una bomba) o menos.
    await rechaza([
      { nombre: "documento.md", datos: MD, metodo: 8, descomprimido: 4 },
    ]);
    await rechaza([
      {
        nombre: "documento.md",
        datos: MD,
        metodo: 8,
        descomprimido: MD.length + 10,
      },
    ]);
  });

  it("rechaza datos que se salen hacia el directorio central", async () => {
    // Con deflate (sin la regla de guardado) y guardado con los dos tamaños
    // iguales: solo puede rechazarlo la comprobación de límites.
    for (const metodo of [8, 0]) {
      await expect(
        leer([
          {
            nombre: "documento.md",
            datos: MD,
            metodo,
            comprimido: 5000,
            ...(metodo === 0 ? { descomprimido: 5000 } : {}),
          },
        ]),
      ).rejects.toThrow("Los datos se salen del archivo.");
    }
  });

  it("rechaza zip64", async () => {
    const extra = new Uint8Array([0x01, 0x00, 0x08, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
    await rechaza([{ nombre: "documento.md", datos: MD, extra }]);
    await rechaza([
      { nombre: "documento.md", datos: MD, descomprimido: 0xffffffff },
    ]);
    const localizador = new Uint8Array(20);
    new DataView(localizador.buffer).setUint32(0, 0x07064b50, true);
    await rechaza([{ nombre: "documento.md", datos: MD }], {
      antesDelFin: localizador,
    });
    await rechaza([{ nombre: "documento.md", datos: MD }], { total: 0xffff });
  });

  it("rechaza entradas cifradas", async () => {
    await rechaza([{ nombre: "documento.md", datos: MD, bits: 1 }]);
    await rechaza([{ nombre: "documento.md", datos: MD, bits: 0x40 }]);
  });

  it("rechaza métodos que no son guardado ni deflate", async () => {
    await rechaza([{ nombre: "documento.md", datos: MD, metodo: 12 }]);
  });

  it("rechaza bytes de más tras el fin o un recuento que no cuadra", async () => {
    await rechaza([{ nombre: "documento.md", datos: MD }], {
      despues: new Uint8Array([1, 2, 3]),
    });
    await rechaza([{ nombre: "documento.md", datos: MD }], { total: 2 });
  });

  it("rechaza lo que no es un .zip", async () => {
    await expect(
      leerZip(blobZip(new TextEncoder().encode("no soy un zip, de verdad"))),
    ).rejects.toBeInstanceOf(ErrorLectura);
    await expect(leerZip(blobZip(new Uint8Array()))).rejects.toBeInstanceOf(
      ErrorLectura,
    );
  });

  it("rechaza un .md que pasa del tope", async () => {
    await rechaza([
      {
        nombre: "documento.md",
        datos: MD,
        metodo: 8,
        descomprimido: TOPES.bytesMarkdown + 1,
      },
    ]);
  });

  it("rechaza más imágenes que el tope", async () => {
    const imagenes = Array.from({ length: TOPES.imagenes + 1 }, (_, i) => ({
      nombre: `${CARPETA}/imagen-${String(i + 1).padStart(3, "0")}.png`,
      datos: PNG,
    }));
    await rechaza([{ nombre: "documento.md", datos: MD }, ...imagenes]);
  });

  it("acepta el tope de imágenes justo", async () => {
    const imagenes = Array.from({ length: TOPES.imagenes }, (_, i) => ({
      nombre: `${CARPETA}/imagen-${String(i + 1).padStart(3, "0")}.png`,
      datos: PNG,
    }));
    const contenido = await leer([
      { nombre: "documento.md", datos: MD },
      ...imagenes,
    ]);
    expect(contenido.imagenes.size).toBe(TOPES.imagenes);
  });

  it("rechaza lo que entre todo pasa del tope", async () => {
    await rechaza([
      { nombre: "documento.md", datos: MD },
      {
        nombre: `${CARPETA}/imagen-001.png`,
        datos: PNG,
        metodo: 8,
        descomprimido: TOPES.bytesTotal,
      },
    ]);
  });
});
