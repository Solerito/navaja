/**
 * Tipos básicos del contrato sin dependencias, para que `textos/es.ts`
 * pueda usarlos sin crear una importación circular con `contrato.ts`.
 */

/** Dónde se ejecuta una herramienta. De aquí sale su etiqueta de privacidad. */
export type Donde = "navegador" | "servidor" | "servidor-ia";

/**
 * Motivos por los que una herramienta puede fallar. Cada uno tiene su mensaje en `es.ts`.
 * Los que manda el servidor son los mismos literales que en `apps/api` (kebab-case).
 */
export type CodigoError =
  | "sin-archivos"
  | "demasiados-archivos"
  | "no-es-pdf"
  | "demasiado-grande"
  | "opciones-no-validas"
  | "cancelado"
  | "desconocido"
  // Del sistema de trabajos del servidor.
  | "tiempo-agotado"
  | "subida-lenta"
  | "cola-llena"
  | "trabajo-no-encontrado";
