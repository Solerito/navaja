import type { ReactNode } from "react";
import { type Donde, etiquetaPrivacidad } from "@/herramientas/contrato";

const ESTILOS: Record<Donde, string> = {
  navegador: "bg-navegador-fondo text-navegador",
  servidor: "bg-servidor-fondo text-servidor",
  "servidor-ia": "bg-ia-fondo text-ia",
};

/** Trazos de 24×24 para cada sitio: un equipo, un servidor y una salida hacia fuera. */
const ICONOS: Record<Donde, ReactNode> = {
  navegador: (
    <>
      <rect x="3" y="4" width="18" height="12" rx="1.5" />
      <path d="M8 20h8M12 16v4" />
    </>
  ),
  servidor: (
    <>
      <rect x="4" y="4" width="16" height="7" rx="1.5" />
      <rect x="4" y="13" width="16" height="7" rx="1.5" />
      <path d="M8 7.5h.01M8 16.5h.01" />
    </>
  ),
  "servidor-ia": (
    <>
      <path d="M14 4h6v6M20 4l-9 9" />
      <path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" />
    </>
  ),
};

/** Dice dónde se procesa el archivo, con el texto exacto de la sección Privacidad. */
export function EtiquetaPrivacidad({ donde }: { donde: Donde }) {
  return (
    <p
      className={`flex items-start gap-2 rounded-md px-3 py-2 text-sm leading-snug ${ESTILOS[donde]}`}
      data-donde={donde}
    >
      <svg
        aria-hidden="true"
        className="mt-px size-4 shrink-0"
        fill="none"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
        viewBox="0 0 24 24"
      >
        {ICONOS[donde]}
      </svg>
      <span>{etiquetaPrivacidad(donde)}</span>
    </p>
  );
}
