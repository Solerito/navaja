/**
 * Entrada del worker de pdf.js. El empaquetador lo publica como un archivo más
 * del sitio (en `/_next/static`), así que no se pide nada a ningún CDN. Al
 * cargarse dentro de un worker, pdf.js se pone a escuchar él solo.
 */
import "pdfjs-dist/build/pdf.worker.mjs";
