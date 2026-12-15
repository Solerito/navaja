import type { Ref } from "react";
import { textos } from "@/textos/es";

interface PropiedadesProgreso {
  fraccion: number | null;
  /** En qué punto va (p. ej. «En cola…»), bajo «Procesando…». */
  detalle?: string;
  /** El flujo lleva aquí el foco cuando desaparece el botón «Procesar». */
  ref?: Ref<HTMLParagraphElement>;
}

/**
 * Barra de progreso nativa. Sin fracción conocida queda indeterminada.
 * «Procesando…» se lee al recibir el foco; los cambios de `detalle` los anuncia
 * la región de estado del flujo, así que este texto no es una región viva.
 */
export function Progreso({ fraccion, detalle, ref }: PropiedadesProgreso) {
  return (
    <div className="flex flex-col gap-3">
      <p
        className="font-semibold text-lg focus-visible:outline-none"
        ref={ref}
        tabIndex={-1}
      >
        {textos.flujo.procesando}
      </p>
      {detalle === undefined ? null : <p className="text-acero">{detalle}</p>}
      <progress
        aria-label={textos.flujo.progreso}
        className="h-2 w-full accent-filo"
        max={1}
        value={fraccion ?? undefined}
      />
    </div>
  );
}
