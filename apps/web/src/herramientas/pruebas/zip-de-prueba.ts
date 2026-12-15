import { crc32 } from "../pdf-a-markdown/leer-resultado";

/**
 * `.zip` escritos a mano para las pruebas, como los del servidor (sin zip64,
 * sin cifrar, sin descriptor de datos) o estropeados a propósito. Sin
 * bibliotecas: deflate con `CompressionStream("deflate-raw")`.
 */

export interface EntradaZip {
  readonly nombre: string;
  readonly datos: Uint8Array | string;
  /** 0 (guardado, por defecto) u 8 (deflate). Otro valor se escribe tal cual. */
  readonly metodo?: number;
  /** Para estropearlo: el CRC-32, el tamaño descomprimido o los bits que se declaran. */
  readonly crc?: number;
  readonly descomprimido?: number;
  readonly comprimido?: number;
  readonly bits?: number;
  /** Bloque extra (en la cabecera local y en la central). */
  readonly extra?: Uint8Array;
}

export interface OpcionesZip {
  /** Bytes antes del fin del directorio central (por ejemplo, un localizador de zip64). */
  readonly antesDelFin?: Uint8Array;
  /** Bytes de más al final del archivo. */
  readonly despues?: Uint8Array;
  /** Número de entradas que dice el fin (por defecto, las que hay). */
  readonly total?: number;
}

const codificador = new TextEncoder();

function bytesDe(datos: Uint8Array | string): Uint8Array {
  return typeof datos === "string" ? codificador.encode(datos) : datos;
}

export async function deflate(datos: Uint8Array): Promise<Uint8Array> {
  const flujo = new Blob([datos as Uint8Array<ArrayBuffer>])
    .stream()
    .pipeThrough(new CompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(flujo).arrayBuffer());
}

class Escritor {
  readonly partes: Uint8Array[] = [];
  longitud = 0;

  bytes(datos: Uint8Array) {
    this.partes.push(datos);
    this.longitud += datos.byteLength;
  }

  u16(valor: number) {
    const b = new Uint8Array(2);
    new DataView(b.buffer).setUint16(0, valor, true);
    this.bytes(b);
  }

  u32(valor: number) {
    const b = new Uint8Array(4);
    new DataView(b.buffer).setUint32(0, valor >>> 0, true);
    this.bytes(b);
  }

  unir(): Uint8Array {
    const salida = new Uint8Array(this.longitud);
    let i = 0;
    for (const parte of this.partes) {
      salida.set(parte, i);
      i += parte.byteLength;
    }
    return salida;
  }
}

export async function crearZip(
  entradas: readonly EntradaZip[],
  opciones: OpcionesZip = {},
): Promise<Uint8Array> {
  const zip = new Escritor();
  const central = new Escritor();
  for (const entrada of entradas) {
    const datos = bytesDe(entrada.datos);
    const metodo = entrada.metodo ?? 0;
    const guardados = metodo === 8 ? await deflate(datos) : datos;
    const nombre = codificador.encode(entrada.nombre);
    const extra = entrada.extra ?? new Uint8Array();
    const crc = entrada.crc ?? crc32(datos);
    const comprimido = entrada.comprimido ?? guardados.byteLength;
    const descomprimido = entrada.descomprimido ?? datos.byteLength;
    const bits = entrada.bits ?? 0;
    const local = zip.longitud;
    zip.u32(0x04034b50);
    zip.u16(20);
    zip.u16(bits);
    zip.u16(metodo);
    zip.u16(0);
    zip.u16(0x21);
    zip.u32(crc);
    zip.u32(comprimido);
    zip.u32(descomprimido);
    zip.u16(nombre.byteLength);
    zip.u16(extra.byteLength);
    zip.bytes(nombre);
    zip.bytes(extra);
    zip.bytes(guardados);

    central.u32(0x02014b50);
    central.u16(20);
    central.u16(20);
    central.u16(bits);
    central.u16(metodo);
    central.u16(0);
    central.u16(0x21);
    central.u32(crc);
    central.u32(comprimido);
    central.u32(descomprimido);
    central.u16(nombre.byteLength);
    central.u16(extra.byteLength);
    central.u16(0);
    central.u16(0);
    central.u16(0);
    central.u32(0);
    central.u32(local);
    central.bytes(nombre);
    central.bytes(extra);
  }
  const inicioCentral = zip.longitud;
  const directorio = central.unir();
  zip.bytes(directorio);
  if (opciones.antesDelFin !== undefined) {
    zip.bytes(opciones.antesDelFin);
  }
  const total = opciones.total ?? entradas.length;
  zip.u32(0x06054b50);
  zip.u16(0);
  zip.u16(0);
  zip.u16(total);
  zip.u16(total);
  zip.u32(directorio.byteLength);
  zip.u32(inicioCentral);
  zip.u16(0);
  if (opciones.despues !== undefined) {
    zip.bytes(opciones.despues);
  }
  return zip.unir();
}

export function blobZip(bytes: Uint8Array): Blob {
  return new Blob([bytes as Uint8Array<ArrayBuffer>], {
    type: "application/zip",
  });
}

/** Cabecera PNG mínima: la vista no decodifica la imagen, solo la sirve. */
export const PNG = new Uint8Array([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4,
]);
export const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 5, 6, 7, 8]);
