/**
 * Lee en el navegador el resultado de PDF a Markdown para la vista previa: el
 * texto de `documento.md` y, si es un `.zip`, sus imágenes. Lo que no cuadre
 * con lo que escribe el servidor se rechaza con `ErrorLectura`: entonces la
 * vista previa dice que no se puede mostrar y la descarga sigue igual.
 *
 * El `.zip` se lee a mano, sin bibliotecas: solo hace falta lo que escribe el
 * servidor (Python `zipfile`, sin zip64, sin cifrar, con las imágenes guardadas
 * tal cual y el `.md` con deflate). Se busca el fin del directorio central, se
 * recorren sus entradas y cada una se comprueba contra su cabecera local; solo
 * valen `documento.md` y las imágenes con el nombre que pone el servidor. Se
 * descomprime con `DecompressionStream("deflate-raw")`, sin pasar del tamaño
 * que declara la entrada, y se comprueba el CRC-32.
 */

export const NOMBRE_MD = "documento.md";

/** Las rutas de imagen que escribe el servidor (`imagenes-<id>/imagen-001.png`). */
export const RUTA_IMAGEN = /^imagenes-[a-z0-9]{6}\/imagen-\d{3}\.(png|jpg)$/;

/** Los topes del servidor (`rapido.py`): el `.md`, las imágenes y el `.zip`. */
export const TOPES = {
  bytesMarkdown: 16 * 1024 * 1024,
  imagenes: 200,
  bytesTotal: 50 * 1024 * 1024,
} as const;

const TIPOS_IMAGEN = { png: "image/png", jpg: "image/jpeg" } as const;

export interface ContenidoResultado {
  readonly markdown: string;
  /** Ruta dentro del `.zip` → imagen con su tipo (`image/png` o `image/jpeg`). */
  readonly imagenes: ReadonlyMap<string, Blob>;
}

/** El resultado no es lo que escribe el servidor: no se puede enseñar. */
export class ErrorLectura extends Error {
  constructor(motivo: string) {
    super(motivo);
    this.name = "ErrorLectura";
  }
}

function fallar(motivo: string): never {
  throw new ErrorLectura(motivo);
}

const SIN_IMAGENES: ReadonlyMap<string, Blob> = new Map();

function comoTexto(bytes: Uint8Array): string {
  // El servidor escribe UTF-8 (los caracteres que no lo son, como «?»).
  return new TextDecoder("utf-8").decode(bytes);
}

/** El `.md` tal cual o el contenido del `.zip`, según el tipo del `Blob`. */
export async function leerResultado(datos: Blob): Promise<ContenidoResultado> {
  if (datos.type === "text/markdown") {
    if (datos.size > TOPES.bytesMarkdown) {
      fallar("El .md pasa del tope.");
    }
    return {
      markdown: comoTexto(new Uint8Array(await datos.arrayBuffer())),
      imagenes: SIN_IMAGENES,
    };
  }
  if (datos.type === "application/zip") {
    return leerZip(datos);
  }
  return fallar("Tipo de resultado desconocido.");
}

// --- CRC-32 (el de zip, polinomio 0xEDB88320) --------------------------------

let tablaCrc: Uint32Array | undefined;

function tabla(): Uint32Array {
  if (tablaCrc === undefined) {
    tablaCrc = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) {
        c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      }
      tablaCrc[n] = c >>> 0;
    }
  }
  return tablaCrc;
}

export function crc32(bytes: Uint8Array): number {
  const t = tabla();
  let crc = 0xffffffff;
  // Con índice: es el bucle caliente (hasta 50 MiB) y así no crea un iterador.
  for (let i = 0; i < bytes.length; i++) {
    crc = t[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

// --- Estructura del .zip ------------------------------------------------------

const FIRMA_FIN = 0x06054b50;
const FIRMA_LOCALIZADOR_ZIP64 = 0x07064b50;
const FIRMA_CENTRAL = 0x02014b50;
const FIRMA_LOCAL = 0x04034b50;
const TAMANO_FIN = 22;
const TAMANO_CENTRAL = 46;
const TAMANO_LOCAL = 30;
const TAMANO_LOCALIZADOR_ZIP64 = 20;
/** El fin del directorio central está en los últimos 22 bytes más el comentario (≤ 64 KiB). */
const BUSQUEDA_FIN = 0xffff + TAMANO_FIN;
const ID_EXTRA_ZIP64 = 0x0001;
/** Bit 0: cifrado; bit 6: cifrado fuerte; bit 13: directorio central cifrado. */
const BITS_CIFRADO = 0x0001 | 0x0040 | 0x2000;
const GUARDADO = 0;
const DEFLATE = 8;

interface Entrada {
  readonly nombre: string;
  readonly metodo: number;
  readonly crc: number;
  readonly comprimido: number;
  readonly descomprimido: number;
  readonly inicio: number;
}

function buscarFin(vista: DataView): number {
  const desde = Math.max(0, vista.byteLength - BUSQUEDA_FIN);
  for (let i = vista.byteLength - TAMANO_FIN; i >= desde; i--) {
    if (vista.getUint32(i, true) === FIRMA_FIN) {
      return i;
    }
  }
  return fallar("Sin fin del directorio central.");
}

/** Sin el bloque extra de zip64 (id 0x0001), que solo hace falta para tamaños de más de 4 GiB. */
function comprobarExtra(vista: DataView, inicio: number, longitud: number) {
  let i = inicio;
  const fin = inicio + longitud;
  while (i + 4 <= fin) {
    const id = vista.getUint16(i, true);
    const tamano = vista.getUint16(i + 2, true);
    if (id === ID_EXTRA_ZIP64) {
      fallar("Zip64.");
    }
    i += 4 + tamano;
  }
}

function leerNombre(bytes: Uint8Array, inicio: number, longitud: number) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(
      bytes.subarray(inicio, inicio + longitud),
    );
  } catch {
    return fallar("Nombre que no es UTF-8.");
  }
}

function leerEntradas(bytes: Uint8Array): Entrada[] {
  const vista = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const fin = buscarFin(vista);
  const disco = vista.getUint16(fin + 4, true);
  const discoCentral = vista.getUint16(fin + 6, true);
  const enDisco = vista.getUint16(fin + 8, true);
  const total = vista.getUint16(fin + 10, true);
  const tamanoCentral = vista.getUint32(fin + 12, true);
  const inicioCentral = vista.getUint32(fin + 16, true);
  const comentario = vista.getUint16(fin + 20, true);
  if (
    total === 0xffff ||
    tamanoCentral === 0xffffffff ||
    inicioCentral === 0xffffffff ||
    (fin >= TAMANO_LOCALIZADOR_ZIP64 &&
      vista.getUint32(fin - TAMANO_LOCALIZADOR_ZIP64, true) ===
        FIRMA_LOCALIZADOR_ZIP64)
  ) {
    fallar("Zip64.");
  }
  if (disco !== 0 || discoCentral !== 0 || enDisco !== total) {
    fallar("Zip en varios discos.");
  }
  if (fin + TAMANO_FIN + comentario !== bytes.byteLength) {
    fallar("Bytes de más tras el fin del directorio central.");
  }
  if (inicioCentral + tamanoCentral !== fin) {
    fallar("El directorio central no acaba donde empieza su fin.");
  }
  if (total > TOPES.imagenes + 1) {
    fallar("Demasiadas entradas.");
  }
  const entradas: Entrada[] = [];
  let i = inicioCentral;
  for (let n = 0; n < total; n++) {
    if (
      i + TAMANO_CENTRAL > fin ||
      vista.getUint32(i, true) !== FIRMA_CENTRAL
    ) {
      fallar("Entrada del directorio central rota.");
    }
    const bits = vista.getUint16(i + 8, true);
    const metodo = vista.getUint16(i + 10, true);
    const crc = vista.getUint32(i + 16, true);
    const comprimido = vista.getUint32(i + 20, true);
    const descomprimido = vista.getUint32(i + 24, true);
    const largoNombre = vista.getUint16(i + 28, true);
    const largoExtra = vista.getUint16(i + 30, true);
    const largoComentario = vista.getUint16(i + 32, true);
    const discoEntrada = vista.getUint16(i + 34, true);
    const local = vista.getUint32(i + 42, true);
    const siguiente =
      i + TAMANO_CENTRAL + largoNombre + largoExtra + largoComentario;
    if (siguiente > fin) {
      fallar("Entrada del directorio central rota.");
    }
    if (bits & BITS_CIFRADO) {
      fallar("Entrada cifrada.");
    }
    if (
      comprimido === 0xffffffff ||
      descomprimido === 0xffffffff ||
      local === 0xffffffff ||
      discoEntrada === 0xffff
    ) {
      fallar("Zip64.");
    }
    comprobarExtra(vista, i + TAMANO_CENTRAL + largoNombre, largoExtra);
    if (metodo !== GUARDADO && metodo !== DEFLATE) {
      fallar("Método de compresión no admitido.");
    }
    if (metodo === GUARDADO && comprimido !== descomprimido) {
      fallar("Tamaños que no cuadran.");
    }
    const nombre = leerNombre(bytes, i + TAMANO_CENTRAL, largoNombre);
    // Cabecera local: misma firma, mismo nombre y mismo método; los datos van detrás.
    if (
      local + TAMANO_LOCAL > inicioCentral ||
      vista.getUint32(local, true) !== FIRMA_LOCAL
    ) {
      fallar("Cabecera local rota.");
    }
    const bitsLocal = vista.getUint16(local + 6, true);
    const metodoLocal = vista.getUint16(local + 8, true);
    const largoNombreLocal = vista.getUint16(local + 26, true);
    const largoExtraLocal = vista.getUint16(local + 28, true);
    if (bitsLocal & BITS_CIFRADO || metodoLocal !== metodo) {
      fallar("La cabecera local no cuadra.");
    }
    if (
      local + TAMANO_LOCAL + largoNombreLocal > inicioCentral ||
      leerNombre(bytes, local + TAMANO_LOCAL, largoNombreLocal) !== nombre
    ) {
      fallar("La cabecera local no cuadra.");
    }
    if (
      local + TAMANO_LOCAL + largoNombreLocal + largoExtraLocal >
      inicioCentral
    ) {
      fallar("Cabecera local rota.");
    }
    comprobarExtra(
      vista,
      local + TAMANO_LOCAL + largoNombreLocal,
      largoExtraLocal,
    );
    const inicio = local + TAMANO_LOCAL + largoNombreLocal + largoExtraLocal;
    if (inicio + comprimido > inicioCentral) {
      fallar("Los datos se salen del archivo.");
    }
    entradas.push({ nombre, metodo, crc, comprimido, descomprimido, inicio });
    i = siguiente;
  }
  if (i !== fin) {
    fallar("Bytes de más en el directorio central.");
  }
  // Dos entradas no pueden compartir bytes (una bomba que repite los mismos datos).
  const ordenadas = [...entradas].sort((a, b) => a.inicio - b.inicio);
  for (let n = 1; n < ordenadas.length; n++) {
    const anterior = ordenadas[n - 1];
    if (anterior.inicio + anterior.comprimido > ordenadas[n].inicio) {
      fallar("Entradas que se solapan.");
    }
  }
  return entradas;
}

function comprobarNombresYTopes(entradas: readonly Entrada[]) {
  // Las imágenes no se cuentan aquí: `leerEntradas` admite como mucho
  // `TOPES.imagenes + 1` entradas y, sin repetidas y con `documento.md`, no
  // caben más de `TOPES.imagenes`.
  const vistos = new Set<string>();
  let total = 0;
  for (const entrada of entradas) {
    if (vistos.has(entrada.nombre)) {
      fallar("Entrada repetida.");
    }
    vistos.add(entrada.nombre);
    if (entrada.nombre === NOMBRE_MD) {
      if (entrada.descomprimido > TOPES.bytesMarkdown) {
        fallar("El .md pasa del tope.");
      }
    } else if (!RUTA_IMAGEN.test(entrada.nombre)) {
      fallar("Nombre no permitido.");
    }
    total += entrada.descomprimido;
  }
  if (!vistos.has(NOMBRE_MD)) {
    fallar("Falta documento.md.");
  }
  if (total > TOPES.bytesTotal) {
    fallar("Pasa de los topes.");
  }
}

/** Descomprime sin pasar de `esperado` bytes: si sale más, se para y falla. */
async function inflar(
  comprimido: Uint8Array<ArrayBuffer>,
  esperado: number,
): Promise<Uint8Array> {
  const salida = new Uint8Array(esperado);
  let escrito = 0;
  // Por `globalThis`: el registro también llega a `proxy.ts`, y Next avisa al
  // compilar de que el runtime Edge no tiene `DecompressionStream`. Esto solo
  // se ejecuta en el navegador, al pintar la vista previa.
  const Descompresor = globalThis.DecompressionStream;
  const lector = new Blob([comprimido])
    .stream()
    .pipeThrough(new Descompresor("deflate-raw"))
    .getReader();
  try {
    for (;;) {
      const { done, value } = await lector.read();
      if (done) {
        break;
      }
      if (escrito + value.byteLength > esperado) {
        fallar("Sale más de lo que declara la entrada.");
      }
      salida.set(value, escrito);
      escrito += value.byteLength;
    }
  } catch (error) {
    await lector.cancel().catch(() => undefined);
    if (error instanceof ErrorLectura) {
      throw error;
    }
    return fallar("Deflate roto.");
  }
  if (escrito !== esperado) {
    fallar("Sale menos de lo que declara la entrada.");
  }
  return salida;
}

async function datosDe(
  bytes: Uint8Array<ArrayBuffer>,
  entrada: Entrada,
): Promise<Uint8Array> {
  const crudos = bytes.subarray(
    entrada.inicio,
    entrada.inicio + entrada.comprimido,
  );
  const datos =
    entrada.metodo === GUARDADO
      ? crudos
      : await inflar(crudos, entrada.descomprimido);
  if (crc32(datos) !== entrada.crc) {
    fallar("CRC-32 que no cuadra.");
  }
  return datos;
}

/**
 * Deja libre el hilo principal un momento, para que la página se siga
 * pintando (y responda) en un móvil mientras se descomprime y se comprueba el
 * CRC-32 de un `.zip` grande.
 */
const BYTES_ENTRE_PAUSAS = 1024 * 1024;

function ceder(): Promise<void> {
  return new Promise((seguir) => setTimeout(seguir, 0));
}

/** El `.md` y las imágenes de un `.zip` del servidor, o `ErrorLectura`. */
export async function leerZip(datos: Blob): Promise<ContenidoResultado> {
  if (datos.size > TOPES.bytesTotal || datos.size < TAMANO_FIN) {
    fallar("Tamaño de .zip imposible.");
  }
  const bytes = new Uint8Array(await datos.arrayBuffer());
  const entradas = leerEntradas(bytes);
  comprobarNombresYTopes(entradas);
  let markdown = "";
  const imagenes = new Map<string, Blob>();
  // Se cede entre entrada y entrada cada `BYTES_ENTRE_PAUSAS`: con cada una, un
  // `setTimeout` puede tardar varios milisegundos, y un `.zip` pequeño se lee
  // de una vez sin que se note.
  let desdeLaPausa = 0;
  for (const entrada of entradas) {
    if (desdeLaPausa >= BYTES_ENTRE_PAUSAS) {
      await ceder();
      desdeLaPausa = 0;
    }
    desdeLaPausa += entrada.descomprimido;
    const contenido = await datosDe(bytes, entrada);
    if (entrada.nombre === NOMBRE_MD) {
      markdown = comoTexto(contenido);
    } else {
      const extension = RUTA_IMAGEN.exec(entrada.nombre)?.[1] as
        | keyof typeof TIPOS_IMAGEN
        | undefined;
      if (extension === undefined) {
        fallar("Nombre no permitido.");
      }
      imagenes.set(
        entrada.nombre,
        new Blob([contenido as Uint8Array<ArrayBuffer>], {
          type: TIPOS_IMAGEN[extension],
        }),
      );
    }
  }
  return { markdown, imagenes };
}
