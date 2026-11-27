import type { ReactNode } from "react";
import { textos } from "@/textos/es";
import type { Aviso, CodigoError, Donde, EtapaServidor } from "./tipos";

export type { Aviso, CodigoError, Donde, EtapaServidor } from "./tipos";

/** Ids con textos en `es.ts`: una herramienta sin nombre ni descripción no compila. */
export type IdHerramienta = keyof typeof textos.herramientas;

/** Qué archivos acepta una herramienta y con qué límites. Sin textos visibles: viven en `es.ts`. */
export interface Ficha<D extends Donde = Donde> {
  /** Slug en kebab-case (`[a-z0-9-]`); es la clave de sus textos en `textos.herramientas`. */
  readonly id: IdHerramienta;
  readonly donde: D;
  readonly entrada: {
    readonly minimoArchivos: number;
    readonly maximoArchivos: number;
  };
  readonly limites: {
    readonly tamanoMaximoBytes: number;
    readonly paginasMaximas: number;
  };
}

export interface Contexto {
  readonly senal?: AbortSignal;
  /** Recibe una fracción entre 0 y 1. */
  readonly avisarProgreso?: (fraccion: number) => void;
  /** Solo las de servidor: en qué punto va el trabajo (subiendo, en cola...). */
  readonly avisarEtapa?: (etapa: EtapaServidor) => void;
}

export interface Resultado {
  readonly nombre: string;
  /** El tipo MIME del resultado es el del propio `Blob` (`datos.type`). */
  readonly datos: Blob;
  /** Lo que hay que explicar junto al resultado (texto en `textos.avisos`). */
  readonly aviso?: Aviso;
}

/** Lo que recibe el componente de opciones de una herramienta. */
export interface PropiedadesOpciones<Opciones> {
  readonly valor: Opciones;
  onCambio(valor: Opciones): void;
}

/** Herramienta que se ejecuta entera en el navegador: el archivo no sale del equipo. */
export interface HerramientaNavegador<Opciones = unknown> {
  readonly ficha: Ficha<"navegador">;
  readonly opcionesPorDefecto: Opciones;
  /**
   * Componente con los controles para elegir las opciones; sin él, se usan las
   * de por defecto. Como método, para que el registro admita cualquier `Opciones`.
   */
  Opciones?(propiedades: PropiedadesOpciones<Opciones>): ReactNode;
  ejecutar(
    archivos: readonly File[],
    opciones: Opciones,
    contexto: Contexto,
  ): Promise<Resultado>;
}

/**
 * Herramienta de servidor: `ejecutarHerramienta` la pasa a `ejecutarEnServidor`
 * (`lib/cliente-api.ts`), que valida la entrada igual y habla con `/api/trabajos`.
 * Las opciones deben ser un objeto: viajan como JSON y el servidor las vuelve a validar.
 */
export interface HerramientaServidor<Opciones = unknown> {
  readonly ficha: Ficha<"servidor" | "servidor-ia">;
  readonly opcionesPorDefecto: Opciones;
  /**
   * Componente con los controles para elegir las opciones; sin él, se usan las
   * de por defecto. Como método, para que el registro admita cualquier `Opciones`.
   */
  Opciones?(propiedades: PropiedadesOpciones<Opciones>): ReactNode;
}

export type Herramienta<Opciones = unknown> =
  | HerramientaNavegador<Opciones>
  | HerramientaServidor<Opciones>;

/** TypeScript no estrecha una unión por un campo anidado (`ficha.donde`), así que se hace aquí. */
export function esDeNavegador<Opciones>(
  herramienta: Herramienta<Opciones>,
): herramienta is HerramientaNavegador<Opciones> {
  return herramienta.ficha.donde === "navegador";
}

export class ErrorHerramienta extends Error {
  readonly codigo: CodigoError;

  constructor(codigo: CodigoError, opciones?: ErrorOptions) {
    super(textos.errores[codigo], opciones);
    this.name = "ErrorHerramienta";
    this.codigo = codigo;
  }
}

export function etiquetaPrivacidad(donde: Donde): string {
  return textos.privacidad.etiquetas[donde];
}

export function textosDeHerramienta(id: IdHerramienta): {
  readonly nombre: string;
  readonly descripcion: string;
} {
  return textos.herramientas[id];
}

const CABECERA_PDF = new TextEncoder().encode("%PDF-");

/** Mira los primeros bytes: el tipo MIME y la extensión los decide quien sube el archivo. */
async function empiezaComoPdf(archivo: Blob): Promise<boolean> {
  // La cabecera se exige en el byte 0, más estricto que algunos lectores; es intencionado.
  const inicio = new Uint8Array(
    await archivo.slice(0, CABECERA_PDF.length).arrayBuffer(),
  );
  return (
    inicio.length === CABECERA_PDF.length &&
    CABECERA_PDF.every((byte, i) => inicio[i] === byte)
  );
}

/**
 * Reglas de un solo archivo: tamaño y cabecera `%PDF-`. Lanza `ErrorHerramienta`
 * si alguna falla. La zona de subida la usa para avisar en cuanto se elige.
 */
export async function validarArchivo(
  ficha: Ficha,
  archivo: File,
): Promise<void> {
  if (archivo.size > ficha.limites.tamanoMaximoBytes) {
    throw new ErrorHerramienta("demasiado-grande");
  }
  if (!(await empiezaComoPdf(archivo))) {
    throw new ErrorHerramienta("no-es-pdf");
  }
}

/** Reglas comunes a todas las herramientas. Lanza `ErrorHerramienta` si alguna falla. */
export async function validarEntrada(
  ficha: Ficha,
  archivos: readonly File[],
): Promise<void> {
  const { minimoArchivos, maximoArchivos } = ficha.entrada;
  if (archivos.length === 0 || archivos.length < minimoArchivos) {
    throw new ErrorHerramienta("sin-archivos");
  }
  if (archivos.length > maximoArchivos) {
    throw new ErrorHerramienta("demasiados-archivos");
  }
  for (const archivo of archivos) {
    await validarArchivo(ficha, archivo);
  }
  // Las páginas y los PDF protegidos se comprueban con pdf-lib en las tareas 07 y 08.
}

/** Un resultado se puede descargar si trae nombre y un `Blob` no vacío con tipo. */
function esResultadoValido(resultado: unknown): resultado is Resultado {
  if (typeof resultado !== "object" || resultado === null) {
    return false;
  }
  const { nombre, datos } = resultado as Partial<
    Record<keyof Resultado, unknown>
  >;
  return (
    typeof nombre === "string" &&
    nombre.trim() !== "" &&
    datos instanceof Blob &&
    datos.size > 0 &&
    datos.type !== ""
  );
}

/**
 * Cualquier fallo como `ErrorHerramienta`: si se ha cancelado, `cancelado`; si ya
 * lo es, tal cual; si no, `desconocido`. Lo usan los dos puntos de ejecución.
 */
export function comoErrorHerramienta(
  error: unknown,
  senal?: AbortSignal,
): ErrorHerramienta {
  if (
    senal?.aborted ||
    (error instanceof DOMException && error.name === "AbortError")
  ) {
    return new ErrorHerramienta("cancelado", { cause: error });
  }
  if (error instanceof ErrorHerramienta) {
    return error;
  }
  return new ErrorHerramienta("desconocido", { cause: error });
}

/**
 * Único punto de entrada para ejecutar una herramienta desde la interfaz. Las de
 * navegador se ejecutan aquí; las de servidor, con `ejecutarEnServidor`, que se
 * carga al usarla (con `import()`, que además evita una importación circular).
 * Falla siempre con `ErrorHerramienta`; al cancelar, con `cancelado`.
 */
export async function ejecutarHerramienta<Opciones>(
  herramienta: Herramienta<Opciones>,
  archivos: readonly File[],
  opciones: Opciones,
  contexto: Contexto = {},
): Promise<Resultado> {
  const { senal } = contexto;
  try {
    senal?.throwIfAborted();
    if (!esDeNavegador(herramienta)) {
      const { ejecutarEnServidor } = await import("@/lib/cliente-api");
      return await ejecutarEnServidor(
        herramienta,
        archivos,
        opciones,
        contexto,
      );
    }
    await validarEntrada(herramienta.ficha, archivos);
    senal?.throwIfAborted();
    const resultado: unknown = await herramienta.ejecutar(
      archivos,
      opciones,
      contexto,
    );
    if (!esResultadoValido(resultado)) {
      throw new ErrorHerramienta("desconocido");
    }
    return resultado;
  } catch (error) {
    throw comoErrorHerramienta(error, senal);
  }
}
