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
  | "total-demasiado-grande"
  | "demasiadas-paginas"
  | "opciones-no-validas"
  | "cancelado"
  | "desconocido"
  // Del sistema de trabajos del servidor.
  | "tiempo-agotado"
  | "subida-lenta"
  | "cola-llena"
  | "trabajo-no-encontrado";

/**
 * Avisos que acompañan a un resultado correcto. Cada uno tiene su texto en `es.ts`.
 * Mismos literales que `Aviso` en `apps/api`. «original-devuelto»: el resultado no
 * mejoraba el archivo y se devuelve el original sin cambios.
 */
export type Aviso = "original-devuelto";

/** En qué punto va un trabajo del servidor, para explicarlo mientras se espera. */
export type EtapaServidor =
  | "subiendo"
  | "en-cola"
  | "procesando"
  | "descargando";
