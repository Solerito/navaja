"use client";

import { type DragEvent, type Ref, useId, useState } from "react";
import { textos } from "@/textos/es";

interface PropiedadesZonaSubida {
  /** Si admite más de un archivo a la vez. */
  varios: boolean;
  /** Límites de la herramienta, ya redactados: se leen junto al campo. */
  descripcion: string;
  deshabilitada?: boolean;
  onArchivos: (archivos: File[]) => void;
  ref?: Ref<HTMLInputElement>;
}

/**
 * Elegir archivos con el selector o soltándolos encima. El campo de archivo es
 * real y está solo oculto a la vista: se llega con el tabulador y la etiqueta,
 * que ocupa toda la zona, lo abre al pulsarla. En pantallas táctiles no se
 * menciona el arrastre porque no existe.
 */
export function ZonaSubida({
  varios,
  descripcion,
  deshabilitada = false,
  onArchivos,
  ref,
}: PropiedadesZonaSubida) {
  const id = useId();
  const idDescripcion = `${id}-descripcion`;
  const [encima, setEncima] = useState(false);

  function alArrastrarEncima(evento: DragEvent<HTMLDivElement>) {
    // Sin esto el navegador abriría el PDF en lugar de soltarlo aquí.
    evento.preventDefault();
    if (!deshabilitada) {
      evento.dataTransfer.dropEffect = "copy";
      setEncima(true);
    } else {
      evento.dataTransfer.dropEffect = "none";
    }
  }

  function alSalir(evento: DragEvent<HTMLDivElement>) {
    // Pasar por encima de un hijo también dispara `dragleave` en el padre.
    if (!evento.currentTarget.contains(evento.relatedTarget as Node | null)) {
      setEncima(false);
    }
  }

  function alSoltar(evento: DragEvent<HTMLDivElement>) {
    evento.preventDefault();
    setEncima(false);
    const archivos = Array.from(evento.dataTransfer.files);
    if (!deshabilitada && archivos.length > 0) {
      onArchivos(archivos);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      {/* biome-ignore lint/a11y/noStaticElementInteractions: soltar es un atajo; el campo de archivo de dentro hace lo mismo con teclado y en móvil. */}
      <div
        className={`rounded-xl border-2 border-dashed motion-safe:transition-colors ${
          encima ? "border-filo bg-superficie" : "border-linea bg-superficie/60"
        } ${deshabilitada ? "opacity-60" : ""}`}
        data-encima={encima || undefined}
        onDragEnter={alArrastrarEncima}
        onDragLeave={alSalir}
        onDragOver={alArrastrarEncima}
        onDrop={alSoltar}
      >
        <input
          accept="application/pdf,.pdf"
          aria-describedby={idDescripcion}
          className="peer sr-only"
          disabled={deshabilitada}
          id={id}
          multiple={varios}
          onChange={(evento) => {
            const archivos = Array.from(evento.currentTarget.files ?? []);
            // Vaciar el campo permite volver a elegir el mismo archivo.
            evento.currentTarget.value = "";
            if (archivos.length > 0) {
              onArchivos(archivos);
            }
          }}
          ref={ref}
          type="file"
        />
        <label
          className={`flex min-h-44 flex-col items-center justify-center gap-2 rounded-[10px] px-4 py-8 text-center peer-focus-visible:outline-3 peer-focus-visible:outline-filo peer-focus-visible:outline-offset-2 ${
            deshabilitada ? "cursor-not-allowed" : "cursor-pointer"
          }`}
          htmlFor={id}
        >
          <svg
            aria-hidden="true"
            className="size-8 text-acero"
            fill="none"
            stroke="currentColor"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth="1.75"
            viewBox="0 0 24 24"
          >
            <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
            <path d="M14 3v5h5M12 17v-6M9 14l3-3 3 3" />
          </svg>
          <span className="boton boton-principal">
            {textos.subida.elegir(varios)}
          </span>
          <span className="hidden text-acero pointer-fine:inline">
            {textos.subida.arrastrar(varios)}
          </span>
        </label>
      </div>
      <p className="text-acero text-sm" id={idDescripcion}>
        {descripcion}
      </p>
    </div>
  );
}
