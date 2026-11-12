import type { Metadata } from "next";
import type { ReactNode } from "react";
import { textos } from "@/textos/es";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: textos.sitio.nombre,
    template: textos.sitio.plantillaTitulo,
  },
  description: textos.sitio.descripcion,
};

export default function DisenoRaiz({ children }: { children: ReactNode }) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
