import { useId } from "react";
import { formatearTamano } from "@/lib/formato";
import { textos } from "@/textos/es";

export interface ArchivoElegido {
  /** Clave estable para React: dos archivos pueden llamarse igual. */
  readonly id: number;
  readonly archivo: File;
}

interface PropiedadesListaArchivos {
  archivos: readonly ArchivoElegido[];
  onQuitar: (id: number) => void;
}

/** Los archivos elegidos, con su tamaño y un botón para quitar cada uno. */
export function ListaArchivos({
  archivos,
  onQuitar,
}: PropiedadesListaArchivos) {
  const idTitulo = useId();
  if (archivos.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby={idTitulo} className="flex flex-col gap-2">
      <h2 className="font-semibold" id={idTitulo}>
        {textos.subida.tituloLista}
      </h2>
      <ul className="divide-y divide-linea rounded-lg border border-linea bg-superficie">
        {archivos.map(({ id, archivo }, indice) => (
          <li className="flex items-center gap-3 py-1 ps-4 pe-1" key={id}>
            <span className="min-w-0 flex-1">
              <span className="block break-words font-medium">
                {archivo.name}
              </span>
              <span className="block text-acero text-sm tabular-nums">
                {formatearTamano(archivo.size)}
              </span>
            </span>
            <button
              aria-label={textos.subida.quitar(
                archivo.name,
                indice + 1,
                archivos.length,
              )}
              className="boton shrink-0 px-3 text-acero hover:text-filo"
              onClick={() => onQuitar(id)}
              type="button"
            >
              {textos.subida.quitarCorto}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
