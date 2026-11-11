import type { Metadata } from "next";
import Link from "next/link";
import { textos } from "@/textos/es";

export const metadata: Metadata = {
  title: `${textos.noEncontrada.titulo} · ${textos.sitio.nombre}`,
};

export default function NoEncontrada() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-2xl flex-col justify-center gap-4 px-6">
      <h1 className="font-semibold text-4xl tracking-tight">
        {textos.noEncontrada.titulo}
      </h1>
      <p className="text-lg">{textos.noEncontrada.descripcion}</p>
      <p>
        <Link className="underline" href="/">
          {textos.noEncontrada.volver}
        </Link>
      </p>
    </main>
  );
}
