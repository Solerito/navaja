"use client";

import { type ComponentType, lazy } from "react";
import type { PropiedadesVistaResultado } from "@/herramientas/contrato";

/** Si la descarga del componente falla, no hay vista previa: queda la descarga. */
function SinVista(): null {
  return null;
}

/**
 * La vista previa, cargada aparte: ni el componente ni markdown-it (que este
 * carga con `import()`) van a las demás páginas.
 *
 * El registro también lo leen la página de servidor y `proxy.ts`: este módulo
 * de cliente hace de frontera, como `unir/lista.ts`. El servidor solo ve una
 * referencia y el `import()` se queda en el navegador como carga diferida.
 */
export const VistaPdfAMarkdown = lazy<ComponentType<PropiedadesVistaResultado>>(
  () =>
    import("./vista-previa").then(
      ({ VistaPrevia }) => ({ default: VistaPrevia }),
      () => ({ default: SinVista }),
    ),
);
