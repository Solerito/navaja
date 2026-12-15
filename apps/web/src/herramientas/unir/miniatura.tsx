"use client";

import { useEffect, useLayoutEffect, useState } from "react";
import { generarMiniatura } from "./miniatura-pdf";

type Estado =
  | { readonly fase: "cargando" }
  | { readonly fase: "lista"; readonly url: string }
  | { readonly fase: "fallo" };

const CARGANDO: Estado = { fase: "cargando" };

/**
 * Primera página del PDF en pequeño. Es decorativa (el nombre va al lado), así
 * que no se lee en voz alta. Si no se puede pintar, queda un hueco neutro.
 */
export function Miniatura({ archivo }: { archivo: File }) {
  const [estado, setEstado] = useState<Estado>(CARGANDO);

  useEffect(() => {
    const controlador = new AbortController();
    let url: string | null = null;
    generarMiniatura(archivo, controlador.signal).then(
      (imagen) => {
        if (!controlador.signal.aborted) {
          url = URL.createObjectURL(imagen);
          setEstado({ fase: "lista", url });
        }
      },
      () => {
        if (!controlador.signal.aborted) {
          setEstado({ fase: "fallo" });
        }
      },
    );
    return () => {
      controlador.abort();
      // La imagen ocupa memoria hasta que se libera su URL.
      if (url !== null) {
        URL.revokeObjectURL(url);
      }
    };
  }, [archivo]);

  // Con `<Activity>` el estado sobrevive a la página oculta: se vuelve a cero
  // para no enseñar luego una URL ya liberada.
  useLayoutEffect(() => () => setEstado(CARGANDO), []);

  return (
    <span
      className="relative flex h-16 w-12 shrink-0 items-center justify-center overflow-hidden rounded border border-linea bg-papel"
      data-estado={estado.fase}
    >
      {estado.fase === "lista" ? (
        // biome-ignore lint/performance/noImgElement: es una URL `blob:` local; `next/image` no aporta nada aquí.
        <img alt="" className="size-full object-contain" src={estado.url} />
      ) : (
        <svg
          aria-hidden="true"
          className={`size-6 text-linea ${
            estado.fase === "cargando" ? "motion-safe:animate-pulse" : ""
          }`}
          fill="none"
          stroke="currentColor"
          strokeLinejoin="round"
          strokeWidth="1.5"
          viewBox="0 0 24 24"
        >
          <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5" />
        </svg>
      )}
    </span>
  );
}
