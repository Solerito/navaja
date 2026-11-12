import type { Ref } from "react";
import { textos } from "@/textos/es";

interface PropiedadesProgreso {
  fraccion: number | null;
  /** El flujo lleva aquí el foco cuando desaparece el botón «Procesar». */
  ref?: Ref<HTMLParagraphElement>;
}

/**
 * Barra de progreso nativa. Sin fracción conocida queda indeterminada.
 * El texto «Procesando…» también lo anuncia la región de estado del flujo.
 */
export function Progreso({ fraccion, ref }: PropiedadesProgreso) {
  return (
    <div className="flex flex-col gap-3">
      <p
        className="font-semibold text-lg focus-visible:outline-none"
        ref={ref}
        tabIndex={-1}
      >
        {textos.flujo.procesando}
      </p>
      <progress
        aria-label={textos.flujo.progreso}
        className="h-2 w-full accent-filo"
        max={1}
        value={fraccion ?? undefined}
      />
    </div>
  );
}
