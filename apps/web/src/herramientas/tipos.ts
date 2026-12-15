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
  /** Entre todos los archivos hay más páginas de las que admite la herramienta. */
  | "demasiadas-paginas"
  /**
   * Está cifrado, de cualquier forma: con contraseña para abrirlo o
   * solo con contraseña de propietario (restricciones de impresión, copia o edición),
   * que al reescribirlo se perderían. Igual en el navegador (unir) y en el servidor,
   * salvo un cifrado que qpdf no conoce (con certificado): unir da `pdf-protegido` y el
   * servidor, `pdf-danado` (ver la decisión 0007).
   */
  | "pdf-protegido"
  /** Dañado, o no es un PDF aunque empiece por `%PDF-`. */
  | "pdf-danado"
  /** Ninguno de los archivos tiene páginas. */
  | "sin-paginas"
  /**
   * Todas las páginas del PDF son imágenes sin texto y el servidor no lee el texto
   * de las imágenes (modo Rápido de `pdf-a-markdown`).
   */
  | "pdf-escaneado"
  /** El navegador se ha quedado sin memoria (archivos demasiado grandes para el equipo). */
  | "sin-memoria"
  | "opciones-no-validas"
  /**
   * Del proveedor de IA del modo Preciso: no hay clave, no responde, responde
   * con un error o tarda demasiado.
   */
  | "ia-no-disponible"
  /** El proveedor de IA no admite más peticiones por ahora (límite de uso). */
  | "ia-cupo-agotado"
  /** El proveedor de IA responde, pero con algo que no se puede usar. */
  | "ia-respuesta-no-valida"
  | "cancelado"
  | "desconocido"
  // Del sistema de trabajos del servidor.
  | "tiempo-agotado"
  | "subida-lenta"
  | "cola-llena"
  | "trabajo-no-encontrado";

/**
 * Avisos que acompañan a un resultado correcto. Cada uno tiene su texto en `es.ts`.
 * Mismos literales que `Aviso` en `apps/api`:
 * - «original-devuelto»: el resultado no mejoraba el archivo (pesaba lo mismo o más,
 *   o se dejaba páginas) y se devuelve el original sin cambios.
 * - «firma-invalidada»: algún archivo tenía una firma digital y el resultado es un
 *   PDF reescrito (comprimido o unido), en el que la firma ya no vale.
 * - «imagenes-omitidas»: el Markdown no lleva todas las imágenes del PDF
 *   (pasaban de los topes de número o de tamaño, o no se han podido extraer).
 * - «paginas-escaneadas»: algunas páginas del PDF parecen escaneadas (son una
 *   imagen, sin texto) y su texto no está en el Markdown: el servidor no lee el
 *   texto de las imágenes.
 */
export type Aviso =
  | "original-devuelto"
  | "firma-invalidada"
  | "imagenes-omitidas"
  | "paginas-escaneadas";

/** En qué punto va un trabajo del servidor, para explicarlo mientras se espera. */
export type EtapaServidor =
  | "subiendo"
  | "en-cola"
  | "procesando"
  | "descargando";
