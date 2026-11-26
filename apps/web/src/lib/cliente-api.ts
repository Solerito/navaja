import {
  type CodigoError,
  type Donde,
  ErrorHerramienta,
  type IdHerramienta,
  type Resultado,
} from "@/herramientas/contrato";

/**
 * Cliente de `/api/trabajos`: crear un trabajo, consultar su estado y descargar
 * el resultado. Todo lo que manda el servidor se comprueba: un valor que no se
 * conoce no se acepta y acaba como error `desconocido`. Los fallos se lanzan
 * siempre como `ErrorHerramienta`, con el mensaje de `es.ts`.
 */

const BASE = "/api/trabajos";

export type EstadoTrabajo = "en-cola" | "procesando" | "terminado" | "error";
export type DondeServidor = Exclude<Donde, "navegador">;

export interface TrabajoCreado {
  readonly id: string;
  readonly donde: DondeServidor;
}

export type EstadoConsultado =
  | {
      readonly estado: "en-cola" | "procesando" | "terminado";
      readonly donde: DondeServidor;
      /** Fracción entre 0 y 1, o `null` si el servidor no la sabe. */
      readonly progreso: number | null;
    }
  | {
      readonly estado: "error";
      readonly donde: DondeServidor;
      readonly codigo: CodigoError;
    };

/**
 * Códigos del servidor que la web sabe explicar. Los demás que puede mandar
 * (`herramienta-no-encontrada`, `tipo-no-admitido`, `trabajo-no-terminado`)
 * son fallos de programación y se muestran como `desconocido`. `cancelado` es
 * solo de la web: si llegara del servidor, tampoco se acepta.
 */
const CODIGOS_DEL_SERVIDOR = [
  "sin-archivos",
  "demasiados-archivos",
  "no-es-pdf",
  "demasiado-grande",
  "opciones-no-validas",
  "desconocido",
  "tiempo-agotado",
  "subida-lenta",
  "cola-llena",
  "trabajo-no-encontrado",
] as const satisfies readonly CodigoError[];

const DONDES_DEL_SERVIDOR = [
  "servidor",
  "servidor-ia",
] as const satisfies readonly DondeServidor[];

const ESTADOS = [
  "en-cola",
  "procesando",
  "terminado",
  "error",
] as const satisfies readonly EstadoTrabajo[];

/** Tipos de resultado que puede devolver el servidor (`TIPOS_MIME_PERMITIDOS`). */
const TIPOS_RESULTADO = [
  "application/pdf",
  "text/markdown",
  "application/zip",
] as const;

/** Como `secrets.token_urlsafe(32)` en el servidor. Va en la URL: nada más entra. */
const PATRON_ID = /^[A-Za-z0-9_-]{43}$/;
/** Nombre de descarga en kebab-case con extensión, como lo exige el contrato del servidor. */
const PATRON_NOMBRE = /^[a-z0-9]+(-[a-z0-9]+)*\.[a-z0-9]+$/;

/** `valor` si es uno de `lista`; si no, `undefined`. Sin mirar el prototipo. */
function deLaLista<T extends string>(
  lista: readonly T[],
  valor: unknown,
): T | undefined {
  return lista.find((elemento) => elemento === valor);
}

/** Código de error del servidor; uno desconocido (o que no es texto) es `desconocido`. */
export function traducirCodigo(valor: unknown): CodigoError {
  return deLaLista(CODIGOS_DEL_SERVIDOR, valor) ?? "desconocido";
}

/** `donde` del servidor; uno desconocido es `null`. */
export function traducirDonde(valor: unknown): DondeServidor | null {
  return deLaLista(DONDES_DEL_SERVIDOR, valor) ?? null;
}

function esObjeto(valor: unknown): valor is Record<string, unknown> {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

function noValida(): never {
  throw new ErrorHerramienta("desconocido");
}

async function pedir(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, { ...init, cache: "no-store" });
  } catch (error) {
    if (
      init.signal?.aborted ||
      (error instanceof DOMException && error.name === "AbortError")
    ) {
      throw new ErrorHerramienta("cancelado", { cause: error });
    }
    throw new ErrorHerramienta("desconocido", { cause: error });
  }
}

async function leerJson(respuesta: Response): Promise<unknown> {
  try {
    return await respuesta.json();
  } catch {
    return undefined;
  }
}

/** Error de una respuesta que no es 2xx, a partir de su `{"codigo": ...}`. */
async function errorDe(respuesta: Response): Promise<ErrorHerramienta> {
  const cuerpo = await leerJson(respuesta);
  const codigo = esObjeto(cuerpo) ? cuerpo.codigo : undefined;
  // Caddy corta los cuerpos demasiado grandes con un 413 sin JSON.
  if (codigo === undefined && respuesta.status === 413) {
    return new ErrorHerramienta("demasiado-grande");
  }
  return new ErrorHerramienta(traducirCodigo(codigo));
}

function comprobarId(id: string): string {
  return PATRON_ID.test(id) ? id : noValida();
}

/**
 * JSON solo con caracteres ASCII: una cabecera no admite otros, así que lo demás
 * va con escapes `\uXXXX`, que el servidor lee igual.
 */
export function jsonEnAscii(valor: unknown): string {
  return JSON.stringify(valor).replace(
    /[\u007f-￿]/g,
    (caracter) => `\\u${caracter.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
}

/** Sube el PDF y crea el trabajo. El cuerpo es el archivo tal cual. */
export async function crearTrabajo(
  idHerramienta: IdHerramienta,
  archivo: Blob,
  opciones: Readonly<Record<string, unknown>> = {},
  senal?: AbortSignal,
): Promise<TrabajoCreado> {
  const consulta = new URLSearchParams({ herramienta: idHerramienta });
  const respuesta = await pedir(`${BASE}?${consulta}`, {
    method: "POST",
    headers: {
      // El tipo lo exige el servidor; el nombre del archivo no se envía.
      "Content-Type": "application/pdf",
      "X-Navaja-Opciones": jsonEnAscii(opciones),
    },
    body: archivo,
    signal: senal,
  });
  if (!respuesta.ok) {
    throw await errorDe(respuesta);
  }
  const cuerpo = await leerJson(respuesta);
  if (!esObjeto(cuerpo) || typeof cuerpo.id !== "string") {
    return noValida();
  }
  const donde = traducirDonde(cuerpo.donde) ?? noValida();
  return { id: comprobarId(cuerpo.id), donde };
}

export async function consultarEstado(
  id: string,
  senal?: AbortSignal,
): Promise<EstadoConsultado> {
  const respuesta = await pedir(`${BASE}/${comprobarId(id)}`, {
    signal: senal,
  });
  if (!respuesta.ok) {
    throw await errorDe(respuesta);
  }
  const cuerpo = await leerJson(respuesta);
  if (!esObjeto(cuerpo)) {
    return noValida();
  }
  const estado = deLaLista(ESTADOS, cuerpo.estado) ?? noValida();
  const donde = traducirDonde(cuerpo.donde) ?? noValida();
  if (estado === "error") {
    return { estado, donde, codigo: traducirCodigo(cuerpo.codigo) };
  }
  const { progreso } = cuerpo;
  const fraccion =
    typeof progreso === "number" &&
    Number.isFinite(progreso) &&
    progreso >= 0 &&
    progreso <= 1
      ? progreso
      : null;
  return { estado, donde, progreso: fraccion };
}

/** El nombre de `Content-Disposition: attachment; filename="..."`, si es válido. */
function nombreDeDescarga(cabecera: string | null): string | undefined {
  const nombre = /^attachment;\s*filename="([^"]*)"$/.exec(
    cabecera?.trim() ?? "",
  )?.[1];
  return nombre !== undefined && PATRON_NOMBRE.test(nombre)
    ? nombre
    : undefined;
}

/** Descarga el resultado. El servidor borra el trabajo en cuanto lo sirve. */
export async function descargarResultado(
  id: string,
  senal?: AbortSignal,
): Promise<Resultado> {
  const respuesta = await pedir(`${BASE}/${comprobarId(id)}/resultado`, {
    signal: senal,
  });
  if (!respuesta.ok) {
    throw await errorDe(respuesta);
  }
  const tipo =
    deLaLista(
      TIPOS_RESULTADO,
      respuesta.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase(),
    ) ?? noValida();
  const nombre =
    nombreDeDescarga(respuesta.headers.get("Content-Disposition")) ??
    noValida();
  let datos: Blob;
  try {
    datos = await respuesta.blob();
  } catch (error) {
    if (senal?.aborted) {
      throw new ErrorHerramienta("cancelado", { cause: error });
    }
    throw new ErrorHerramienta("desconocido", { cause: error });
  }
  if (datos.size === 0) {
    return noValida();
  }
  return { nombre, datos: new Blob([datos], { type: tipo }) };
}
