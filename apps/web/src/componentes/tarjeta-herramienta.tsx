import Link from "next/link";
import { type Ficha, textosDeHerramienta } from "@/herramientas/contrato";
import { EtiquetaPrivacidad } from "./etiqueta-privacidad";

const BORDE: Record<Ficha["donde"], string> = {
  navegador: "border-l-navegador",
  servidor: "border-l-servidor",
  "servidor-ia": "border-l-ia",
};

/**
 * Una herramienta en el inicio. Toda la tarjeta es pulsable, pero el enlace
 * solo lleva el nombre para que el lector de pantalla no lea la tarjeta entera.
 * El borde izquierdo repite el color de dónde se procesa.
 */
export function TarjetaHerramienta({ ficha }: { ficha: Ficha }) {
  const { nombre, descripcion } = textosDeHerramienta(ficha.id);
  return (
    <article
      className={`relative flex flex-col gap-3 rounded-r-lg border-l-4 bg-superficie p-4 has-[a:focus-visible]:outline-3 has-[a:focus-visible]:outline-filo has-[a:focus-visible]:outline-offset-2 hover:bg-linea/40 sm:p-5 ${BORDE[ficha.donde]}`}
    >
      <h3 className="font-semibold text-lg leading-tight">
        <Link
          className="after:absolute after:inset-0 focus-visible:outline-none"
          href={`/herramientas/${ficha.id}`}
        >
          {nombre}
        </Link>
      </h3>
      <p className="text-acero">{descripcion}</p>
      <EtiquetaPrivacidad donde={ficha.donde} />
    </article>
  );
}
