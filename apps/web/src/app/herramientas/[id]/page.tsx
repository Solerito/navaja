import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { EtiquetaPrivacidad } from "@/componentes/etiqueta-privacidad";
import { FlujoHerramienta } from "@/componentes/flujo-herramienta";
import { textosDeHerramienta } from "@/herramientas/contrato";
import { herramientas, obtenerHerramienta } from "@/herramientas/registro";
import { textos } from "@/textos/es";

/**
 * La primera petición a un id que no se generó al construir espera a la página
 * completa en vez de enviar antes el esqueleto. Así `notFound()` llega antes de
 * empezar la respuesta y un id fuera del registro da 404 desde la primera vez,
 * no un 200 con la página de error.
 */
export const ensureStatic = "navigation";

interface PropiedadesPagina {
  params: Promise<{ id: string }>;
}

/**
 * Solo existen las páginas de las herramientas del registro: se generan al
 * construir. Con `cacheComponents` hay que devolver al menos un id y no se
 * admite `dynamicParams = false` (rompe el build).
 */
export function generateStaticParams(): { id: string }[] {
  return herramientas.map(({ ficha }) => ({ id: ficha.id }));
}

export async function generateMetadata({
  params,
}: PropiedadesPagina): Promise<Metadata> {
  const herramienta = obtenerHerramienta((await params).id);
  if (herramienta === undefined) {
    return {};
  }
  const { nombre, descripcion } = textosDeHerramienta(herramienta.ficha.id);
  return {
    // La plantilla del diseño raíz añade el nombre del sitio.
    title: nombre,
    description: descripcion,
  };
}

export default async function PaginaHerramienta({ params }: PropiedadesPagina) {
  const herramienta = obtenerHerramienta((await params).id);
  if (herramienta === undefined) {
    notFound();
  }
  const { id, donde } = herramienta.ficha;
  const { nombre, descripcion } = textosDeHerramienta(id);

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-8 px-4 py-8 sm:px-6 sm:py-12">
      <nav>
        <Link
          className="inline-flex min-h-12 items-center font-medium text-acero underline underline-offset-4 hover:text-tinta"
          href="/"
        >
          {textos.herramienta.volver}
        </Link>
      </nav>
      <header className="flex flex-col gap-4">
        <h1 className="font-bold text-3xl tracking-tight sm:text-4xl">
          {nombre}
        </h1>
        <p className="text-acero text-lg">{descripcion}</p>
        <EtiquetaPrivacidad donde={donde} />
      </header>
      <FlujoHerramienta id={id} />
    </main>
  );
}
