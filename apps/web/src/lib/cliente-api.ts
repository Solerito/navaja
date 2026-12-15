import {
  type Aviso,
  type CodigoError,
  type Contexto,
  comoErrorHerramienta,
  type Donde,
  ErrorHerramienta,
  type HerramientaServidor,
  type IdHerramienta,
  type Resultado,
  validarEntrada,
} from "@/herramientas/contrato";
import { textos } from "@/textos/es";

export type { EtapaServidor } from "@/herramientas/contrato";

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
      readonly estado: "en-cola" | "procesando";
      readonly donde: DondeServidor;
      /** Fracción entre 0 y 1, o `null` si el servidor no la sabe. */
      readonly progreso: number | null;
    }
  | {
      readonly estado: "terminado";
      readonly donde: DondeServidor;
      readonly progreso: number | null;
      /** Lo que hay que explicar junto al resultado, o `null`. */
      readonly aviso: Aviso | null;
    }
  | {
      readonly estado: "error";
      readonly donde: DondeServidor;
      readonly codigo: CodigoError;
    };

/**
 * Códigos del servidor que la web sabe explicar. Los demás que puede mandar
 * (`herramienta-no-encontrada`, `tipo-no-admitido`, `trabajo-no-terminado`)
 * son fallos de programación y se muestran como `desconocido`. `cancelado`,
 * `sin-memoria` y `total-demasiado-grande` son solo de la web: si llegaran del
 * servidor, tampoco se aceptan.
 */
const CODIGOS_DEL_SERVIDOR = [
  "sin-archivos",
  "demasiados-archivos",
  "no-es-pdf",
  "demasiado-grande",
  "demasiadas-paginas",
  "pdf-protegido",
  "pdf-danado",
  "sin-paginas",
  "pdf-escaneado",
  "opciones-no-validas",
  "ia-no-disponible",
  "ia-cupo-agotado",
  "ia-respuesta-no-valida",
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

/** Los que la web sabe explicar: los de `textos.avisos`, que tiene uno por cada `Aviso`. */
const AVISOS = Object.keys(textos.avisos) as readonly Aviso[];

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
  if (estado === "terminado") {
    // Un aviso que no se conoce no se puede explicar: la respuesta no vale.
    const aviso =
      cuerpo.aviso === null || cuerpo.aviso === undefined
        ? null
        : (deLaLista(AVISOS, cuerpo.aviso) ?? noValida());
    return { estado, donde, progreso: fraccion, aviso };
  }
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

export interface ContextoServidor extends Contexto {
  /** Milisegundos entre consultas del estado (por defecto, `INTERVALO_CONSULTA_MS`). */
  readonly intervaloMs?: number;
}

/**
 * Cada cuánto se pregunta por el estado: un trabajo dura segundos o minutos y
 * la consulta es una respuesta JSON pequeña.
 */
export const INTERVALO_CONSULTA_MS = 1000;

/** Espera `ms` o hasta que se cancele (entonces falla con `AbortError`). */
function esperar(ms: number, senal?: AbortSignal): Promise<void> {
  return new Promise((resolver, rechazar) => {
    if (senal?.aborted) {
      rechazar(senal.reason);
      return;
    }
    const alCancelar = () => {
      clearTimeout(temporizador);
      rechazar(senal?.reason);
    };
    const temporizador = setTimeout(() => {
      senal?.removeEventListener("abort", alCancelar);
      resolver();
    }, ms);
    senal?.addEventListener("abort", alCancelar, { once: true });
  });
}

/**
 * Pide al servidor que pare el trabajo y borre su carpeta. Sin esperar la
 * respuesta ni avisar de fallos: si no llega, el trabajo caduca igual.
 * `keepalive` hace que se envíe aunque el usuario esté saliendo de la página.
 */
export function cancelarTrabajo(id: string): void {
  fetch(`${BASE}/${comprobarId(id)}`, {
    method: "DELETE",
    keepalive: true,
    cache: "no-store",
  }).catch(() => {});
}

/**
 * Ejecuta una herramienta de servidor (la interfaz llega aquí a través de
 * `ejecutarHerramienta`): valida la entrada igual, sube el archivo,
 * pregunta por el estado hasta que termina y descarga el resultado (una sola
 * vez: el servidor lo borra al servirlo). Al cancelar deja de preguntar y pide
 * al servidor que pare el trabajo y lo borre (`cancelarTrabajo`); si esa
 * petición no llega, lo borra al caducar. Falla siempre con `ErrorHerramienta`.
 */
export async function ejecutarEnServidor<Opciones>(
  herramienta: HerramientaServidor<Opciones>,
  archivos: readonly File[],
  opciones: Opciones,
  contexto: ContextoServidor = {},
): Promise<Resultado> {
  const { senal, avisarEtapa, avisarProgreso } = contexto;
  const intervalo = contexto.intervaloMs ?? INTERVALO_CONSULTA_MS;
  let alCancelar: (() => void) | null = null;
  try {
    senal?.throwIfAborted();
    // El tipo ya lo impide; esto cubre llamadas desde código sin tipos.
    if ((herramienta.ficha.donde as Donde) === "navegador") {
      throw new ErrorHerramienta("desconocido");
    }
    await validarEntrada(herramienta.ficha, archivos);
    if (!esObjeto(opciones)) {
      throw new ErrorHerramienta("opciones-no-validas");
    }
    // Un trabajo lleva un solo archivo (ver `docs/arquitectura.md`).
    const [archivo] = archivos;
    if (archivo === undefined || archivos.length > 1) {
      throw new ErrorHerramienta("demasiados-archivos");
    }
    senal?.throwIfAborted();
    avisarEtapa?.("subiendo");
    const { id } = await crearTrabajo(
      herramienta.ficha.id,
      archivo,
      opciones,
      senal,
    );
    alCancelar = () => cancelarTrabajo(id);
    if (senal?.aborted) {
      alCancelar();
    }
    senal?.addEventListener("abort", alCancelar, { once: true });
    let aviso: Aviso | null;
    for (;;) {
      const estado = await consultarEstado(id, senal);
      if (estado.estado === "error") {
        throw new ErrorHerramienta(estado.codigo);
      }
      if (estado.estado === "terminado") {
        aviso = estado.aviso;
        break;
      }
      avisarEtapa?.(estado.estado);
      if (estado.progreso !== null) {
        avisarProgreso?.(estado.progreso);
      }
      await esperar(intervalo, senal);
    }
    avisarEtapa?.("descargando");
    const resultado = await descargarResultado(id, senal);
    return aviso === null ? resultado : { ...resultado, aviso };
  } catch (error) {
    throw comoErrorHerramienta(error, senal);
  } finally {
    if (alCancelar !== null) {
      senal?.removeEventListener("abort", alCancelar);
    }
  }
}
