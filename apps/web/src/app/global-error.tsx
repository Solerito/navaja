"use client"; // Los límites de error tienen que ser componentes de cliente.

import { textos } from "@/textos/es";
import "./globals.css";

/**
 * Sustituye al diseño raíz cuando este falla, así que pinta su propio
 * documento (`<html>` y `<body>`) y carga los estilos por su cuenta.
 */
export default function ErrorGlobal({ retry }: { retry: () => void }) {
  return (
    <html lang="es">
      <body>
        {/* Sin diseño raíz no hay `metadata`: la plantilla se aplica a mano. */}
        <title>
          {textos.sitio.plantillaTitulo.replace(
            "%s",
            textos.errorGlobal.titulo,
          )}
        </title>
        <main className="mx-auto flex min-h-dvh max-w-2xl flex-col justify-center gap-4 px-6">
          <h1 className="font-semibold text-4xl tracking-tight">
            {textos.errorGlobal.titulo}
          </h1>
          <p className="text-lg">{textos.errorGlobal.descripcion}</p>
          <p>
            <button className="underline" type="button" onClick={() => retry()}>
              {textos.errorGlobal.reintentar}
            </button>
          </p>
        </main>
      </body>
    </html>
  );
}
