import { textos } from "@/textos/es";

export default function Inicio() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-2xl flex-col justify-center gap-4 px-6">
      <h1 className="font-semibold text-4xl tracking-tight">
        {textos.sitio.nombre}
      </h1>
      <p className="text-lg">{textos.sitio.descripcion}</p>
    </main>
  );
}
