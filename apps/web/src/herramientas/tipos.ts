/**
 * Tipos básicos del contrato sin dependencias, para que `textos/es.ts`
 * pueda usarlos sin crear una importación circular con `contrato.ts`.
 */

/** Dónde se ejecuta una herramienta. De aquí sale su etiqueta de privacidad. */
export type Donde = "navegador" | "servidor" | "servidor-ia";

/** Motivos por los que una herramienta puede fallar. Cada uno tiene su mensaje en `es.ts`. */
export type CodigoError =
  | "sin-archivos"
  | "demasiados-archivos"
  | "no-es-pdf"
  | "demasiado-grande"
  | "total-demasiado-grande"
  | "demasiadas-paginas"
  /** Pide contraseña para abrirse (o usa un cifrado que no se puede leer sin ella). */
  | "pdf-protegido"
  /** Dañado, o no es un PDF aunque empiece por `%PDF-`. */
  | "pdf-danado"
  /** Ninguno de los archivos tiene páginas. */
  | "sin-paginas"
  /** El navegador se ha quedado sin memoria (archivos demasiado grandes para el equipo). */
  | "sin-memoria"
  | "cancelado"
  | "desconocido";
