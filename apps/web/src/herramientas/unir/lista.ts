"use client";

import { type ComponentType, lazy } from "react";
import { ListaArchivos } from "@/componentes/lista-archivos";
import type { PropiedadesListaArchivos } from "@/herramientas/contrato";

/**
 * La lista con miniaturas, cargada aparte: dnd-kit y pdf.js solo se descargan
 * cuando hay archivos que mostrar en esta herramienta.
 *
 * El registro también lo lee el servidor. Si la página de servidor viera el
 * `import()` de un componente de cliente, el empaquetador lo trataría como
 * parte de la página y lo mandaría a todas. Este módulo de cliente hace de
 * frontera: el servidor solo ve una referencia y el `import()` se queda en el
 * navegador como carga diferida.
 *
 * Si la descarga falla (sin conexión, una versión nueva del sitio), queda la
 * lista genérica: sin miniaturas ni orden, pero la página sigue funcionando.
 */
export const ListaUnir = lazy<ComponentType<PropiedadesListaArchivos>>(() =>
  import("./lista-ordenable").then(
    ({ ListaOrdenable }) => ({ default: ListaOrdenable }),
    () => ({ default: ListaArchivos }),
  ),
);
