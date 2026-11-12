import { useId } from "react";
import { TarjetaHerramienta } from "@/componentes/tarjeta-herramienta";
import { herramientas } from "@/herramientas/registro";
import { textos } from "@/textos/es";

export default function Inicio() {
  const idTitulo = useId();
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-10 px-4 py-12 sm:px-6 sm:py-20">
      <header className="flex flex-col gap-4">
        <h1 className="flex flex-col gap-2 font-black text-5xl tracking-tighter sm:text-6xl">
          {textos.sitio.nombre}
          {/* El filo: una hoja que se estrecha hacia la punta. */}
          <svg
            aria-hidden="true"
            className="h-2 w-40 text-filo sm:w-48"
            preserveAspectRatio="none"
            viewBox="0 0 160 8"
          >
            <path d="M0 0h148l12 8H0z" fill="currentColor" />
          </svg>
        </h1>
        <p className="max-w-prose text-acero text-lg">
          {textos.sitio.descripcion}
        </p>
      </header>
      <section aria-labelledby={idTitulo} className="flex flex-col gap-4">
        <h2 className="font-semibold text-xl" id={idTitulo}>
          {textos.inicio.tituloHerramientas}
        </h2>
        <ul className="flex flex-col gap-3">
          {herramientas.map(({ ficha }) => (
            <li key={ficha.id}>
              <TarjetaHerramienta ficha={ficha} />
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
