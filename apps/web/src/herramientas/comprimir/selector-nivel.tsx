"use client";

import { useId } from "react";
import { textos } from "@/textos/es";
import type { PropiedadesOpciones } from "../contrato";
import { ficha } from "./ficha";
import { NIVELES, type Opciones } from "./opciones";

/**
 * Elegir el nivel: un grupo de botones de opción nativos dentro de un
 * `fieldset`, así el lector de pantalla lee el título del grupo y el nombre de
 * cada nivel (con su descripción aparte), y se cambia con las flechas. Toda la
 * tarjeta es la etiqueta: se puede pulsar en cualquier parte.
 *
 * Debajo, lo que el servidor rechaza o cambia (PDF protegidos, el máximo de
 * páginas y las firmas digitales), antes de pulsar «Procesar», que sube el archivo.
 */
export function SelectorNivel({
  valor,
  onCambio,
}: PropiedadesOpciones<Opciones>) {
  const base = useId();
  const textosNivel = textos.opciones.comprimir;
  return (
    <>
      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1 font-semibold text-lg">
          {textosNivel.titulo}
        </legend>
        {NIVELES.map((nivel) => {
          const { nombre, descripcion } = textosNivel.niveles[nivel];
          const idNombre = `${base}-${nivel}-nombre`;
          const idDescripcion = `${base}-${nivel}-descripcion`;
          return (
            <label
              className="flex min-h-12 cursor-pointer items-start gap-3 rounded-lg border border-linea bg-superficie p-4 has-checked:border-filo"
              key={nivel}
            >
              <input
                aria-describedby={idDescripcion}
                aria-labelledby={idNombre}
                checked={valor.nivel === nivel}
                className="mt-1 size-4 accent-filo"
                name={`${base}-nivel`}
                onChange={() => onCambio({ ...valor, nivel })}
                type="radio"
                value={nivel}
              />
              <span className="flex flex-col gap-0.5">
                <span className="font-medium" id={idNombre}>
                  {nombre}
                </span>
                <span className="text-acero text-sm" id={idDescripcion}>
                  {descripcion}
                </span>
              </span>
            </label>
          );
        })}
      </fieldset>
      <p className="text-acero text-sm">
        {textosNivel.antesDeSubir(ficha.limites.paginasMaximas)}
      </p>
    </>
  );
}
