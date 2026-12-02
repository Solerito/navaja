"use client";

import { useId } from "react";
import { textos } from "@/textos/es";
import type { PropiedadesOpciones } from "../contrato";
import { ficha } from "./ficha";
import { ENLACES, IMAGENES, type Opciones } from "./opciones";

interface PropiedadesGrupo<Valor extends string> {
  readonly base: string;
  readonly nombreGrupo: string;
  readonly titulo: string;
  readonly valores: readonly Valor[];
  readonly textosValor: Readonly<
    Record<Valor, { readonly nombre: string; readonly descripcion: string }>
  >;
  readonly elegido: Valor;
  readonly onElegir: (valor: Valor) => void;
  readonly desactivado?: boolean;
  readonly nota?: string;
}

/**
 * Un grupo de botones de opción nativos dentro de un `fieldset`, como el nivel
 * de `comprimir`: el lector de pantalla lee el título del grupo y el nombre de
 * cada opción (con su descripción aparte), y se cambia con las flechas. Toda
 * la tarjeta es la etiqueta. Con `desactivado`, el `fieldset` desactiva todos
 * sus botones y la nota dice por qué.
 */
function Grupo<Valor extends string>({
  base,
  nombreGrupo,
  titulo,
  valores,
  textosValor,
  elegido,
  onElegir,
  desactivado = false,
  nota,
}: PropiedadesGrupo<Valor>) {
  const idNota = `${base}-${nombreGrupo}-nota`;
  return (
    <fieldset
      aria-describedby={nota === undefined ? undefined : idNota}
      className="flex flex-col gap-3 disabled:opacity-60"
      disabled={desactivado}
    >
      <legend className="mb-1 font-semibold text-lg">{titulo}</legend>
      {nota === undefined ? null : (
        <p className="text-acero text-sm" id={idNota}>
          {nota}
        </p>
      )}
      {valores.map((valor) => {
        const { nombre, descripcion } = textosValor[valor];
        const idNombre = `${base}-${nombreGrupo}-${valor}-nombre`;
        const idDescripcion = `${base}-${nombreGrupo}-${valor}-descripcion`;
        return (
          <label
            className="flex min-h-12 cursor-pointer items-start gap-3 rounded-lg border border-linea bg-superficie p-4 has-checked:border-filo has-disabled:cursor-not-allowed"
            key={valor}
          >
            <input
              aria-describedby={idDescripcion}
              aria-labelledby={idNombre}
              checked={elegido === valor}
              className="mt-1 size-4 accent-filo"
              name={`${base}-${nombreGrupo}`}
              onChange={() => onElegir(valor)}
              type="radio"
              value={valor}
            />
            <span className="flex flex-col gap-0.5">
              <span className="font-medium" id={idNombre}>
                {nombre}
              </span>
              <span
                className="break-words text-acero text-sm"
                id={idDescripcion}
              >
                {descripcion}
              </span>
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}

/**
 * Las opciones de PDF a Markdown: si se incluyen las imágenes (un `.zip`) o
 * solo el `.md`, y cómo se enlazan. Sin imágenes no hay enlaces: ese grupo se
 * desactiva, aunque guarda lo elegido por si se vuelven a incluir.
 *
 * Debajo, qué PDF no admite el servidor y qué se descarga, antes de pulsar
 * «Procesar», que sube el archivo. Que se procesa en el servidor ya lo dice
 * la etiqueta de privacidad de la página.
 */
export function SelectorOpciones({
  valor,
  onCambio,
}: PropiedadesOpciones<Opciones>) {
  const base = useId();
  const textosOpciones = textos.opciones["pdf-a-markdown"];
  const sinImagenes = valor.imagenes === "omitir";
  return (
    <>
      <Grupo
        base={base}
        elegido={valor.imagenes}
        nombreGrupo="imagenes"
        onElegir={(imagenes) => onCambio({ ...valor, imagenes })}
        textosValor={textosOpciones.imagenes.valores}
        titulo={textosOpciones.imagenes.titulo}
        valores={IMAGENES}
      />
      <Grupo
        base={base}
        desactivado={sinImagenes}
        elegido={valor.enlaces}
        nombreGrupo="enlaces"
        nota={sinImagenes ? textosOpciones.enlaces.sinImagenes : undefined}
        onElegir={(enlaces) => onCambio({ ...valor, enlaces })}
        textosValor={textosOpciones.enlaces.valores}
        titulo={textosOpciones.enlaces.titulo}
        valores={ENLACES}
      />
      <p className="text-acero text-sm">
        {textosOpciones.antesDeSubir(ficha.limites.paginasMaximas)}
      </p>
    </>
  );
}
