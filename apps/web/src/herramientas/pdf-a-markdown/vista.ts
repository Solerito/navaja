"use client";

import { type ComponentType, createElement, lazy } from "react";
import type { PropiedadesVistaResultado } from "@/herramientas/contrato";
import { textos } from "@/textos/es";

/**
 * Si la descarga del componente falla (sin conexión, una versión nueva del
 * sitio), lo dice como la vista cuando no puede leer el resultado: la descarga
 * de arriba sigue funcionando. Sin JSX, para que este módulo frontera siga
 * siendo pequeño y `.ts`.
 */
function SinVista() {
  return createElement(
    "p",
    { className: "rounded-lg border border-linea bg-fondo p-3" },
    textos.vistaMarkdown.noDisponible,
  );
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
