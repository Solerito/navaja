"use client";

import {
  type Announcements,
  closestCenter,
  DndContext,
  type DragEndEvent,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  type UniqueIdentifier,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useEffect, useId, useRef } from "react";
import type {
  ArchivoElegido,
  PropiedadesListaArchivos,
} from "@/herramientas/contrato";
import { formatearTamano } from "@/lib/formato";
import { textos } from "@/textos/es";
import { Miniatura } from "./miniatura";

type Accion = "subir" | "bajar";

/**
 * Archivos con miniatura que se ordenan arrastrando por el asa (ratón, dedo o
 * teclado) o con los botones de subir y bajar. El orden de la lista es el de
 * la unión. Mover lo hace el flujo, que además lo anuncia.
 */
export function ListaOrdenable({
  archivos,
  onQuitar,
  onMover,
}: PropiedadesListaArchivos) {
  const idTitulo = useId();
  const idInstrucciones = useId();
  const lista = useRef<HTMLUListElement>(null);
  /** Botón que debe recibir el foco tras mover: el pulsado puede quedar desactivado. */
  const focoPendiente = useRef<{ id: number; accion: Accion } | null>(null);
  /** Al coger, dnd-kit avisa de que está sobre sí mismo: eso no se anuncia. */
  const haSalido = useRef(false);

  // Ratón y dedo por separado: el táctil no se confunde con el desplazamiento
  // porque solo se arrastra desde el asa, que no desplaza la página.
  const sensores = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 4 } }),
    useSensor(TouchSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );

  const total = archivos.length;
  const ids = archivos.map(({ id }) => id);
  const indiceDe = (id: UniqueIdentifier) => ids.indexOf(Number(id));
  const nombreDe = (id: UniqueIdentifier) =>
    archivos[indiceDe(id)]?.archivo.name ?? "";

  const anuncios: Announcements = {
    onDragStart: ({ active }) => {
      haSalido.current = false;
      return textos.orden.anuncios.cogido(
        nombreDe(active.id),
        indiceDe(active.id) + 1,
        total,
      );
    },
    onDragOver: ({ active, over }) => {
      if (!haSalido.current && over?.id === active.id) {
        return undefined;
      }
      haSalido.current = true;
      return over === null
        ? textos.orden.anuncios.fuera(nombreDe(active.id))
        : textos.orden.anuncios.encima(
            nombreDe(active.id),
            indiceDe(over.id) + 1,
            total,
          );
    },
    // Al soltar lo anuncia el flujo, igual que con los botones.
    onDragEnd: () => undefined,
    onDragCancel: ({ active }) =>
      textos.orden.anuncios.cancelado(
        nombreDe(active.id),
        indiceDe(active.id) + 1,
        total,
      ),
  };

  function alSoltar({ active, over }: DragEndEvent) {
    const destino = indiceDe(over === null ? active.id : over.id);
    // Si la lista ha cambiado mientras se arrastraba, no hay a dónde moverlo.
    if (destino !== -1) {
      onMover(Number(active.id), destino);
    }
  }

  function moverConBoton(id: number, indice: number, accion: Accion) {
    const destino = accion === "subir" ? indice - 1 : indice + 1;
    // En un extremo el botón pulsado se desactiva: el foco pasa al otro.
    const enExtremo = destino === 0 || destino === total - 1;
    const otra: Accion = accion === "subir" ? "bajar" : "subir";
    focoPendiente.current = { id, accion: enExtremo ? otra : accion };
    onMover(id, destino);
  }

  useEffect(() => {
    const pendiente = focoPendiente.current;
    if (pendiente === null) {
      return;
    }
    focoPendiente.current = null;
    lista.current
      ?.querySelector<HTMLButtonElement>(
        `[data-id="${pendiente.id}"] [data-accion="${pendiente.accion}"]`,
      )
      ?.focus();
  });

  return (
    <section aria-labelledby={idTitulo} className="flex flex-col gap-2">
      <h2 className="font-semibold" id={idTitulo}>
        {textos.orden.titulo}
      </h2>
      <p className="text-acero text-sm" id={idInstrucciones}>
        {textos.orden.instrucciones}
      </p>
      <DndContext
        accessibility={{
          announcements: anuncios,
          screenReaderInstructions: {
            draggable: textos.orden.instruccionesLector,
          },
        }}
        collisionDetection={closestCenter}
        onDragEnd={alSoltar}
        sensors={sensores}
      >
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          <ul
            aria-describedby={idInstrucciones}
            className="flex flex-col gap-2"
            ref={lista}
          >
            {archivos.map((elegido, indice) => (
              <Fila
                elegido={elegido}
                indice={indice}
                key={elegido.id}
                onBajar={() => moverConBoton(elegido.id, indice, "bajar")}
                onQuitar={() => onQuitar(elegido.id)}
                onSubir={() => moverConBoton(elegido.id, indice, "subir")}
                total={total}
              />
            ))}
          </ul>
        </SortableContext>
      </DndContext>
    </section>
  );
}

interface PropiedadesFila {
  elegido: ArchivoElegido;
  indice: number;
  total: number;
  onSubir: () => void;
  onBajar: () => void;
  onQuitar: () => void;
}

function Fila({
  elegido: { id, archivo },
  indice,
  total,
  onSubir,
  onBajar,
  onQuitar,
}: PropiedadesFila) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id, attributes: { roleDescription: textos.orden.rolAsa } });
  const posicion = indice + 1;
  const nombre = archivo.name;

  return (
    <li
      className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border bg-superficie p-1 pe-2 sm:flex-nowrap ${
        isDragging
          ? "relative z-10 border-acero shadow-lg"
          : "border-linea shadow-none"
      }`}
      data-id={id}
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
    >
      <div className="flex min-w-0 flex-1 basis-full items-center gap-3 sm:basis-auto">
        <button
          ref={setActivatorNodeRef}
          {...attributes}
          {...listeners}
          aria-label={textos.orden.asa(nombre, posicion, total)}
          className={`boton shrink-0 touch-none px-2 text-acero hover:text-tinta ${
            isDragging ? "cursor-grabbing" : "cursor-grab"
          }`}
          type="button"
        >
          <svg
            aria-hidden="true"
            className="size-5"
            fill="currentColor"
            viewBox="0 0 20 20"
          >
            <circle cx="7" cy="5" r="1.5" />
            <circle cx="13" cy="5" r="1.5" />
            <circle cx="7" cy="10" r="1.5" />
            <circle cx="13" cy="10" r="1.5" />
            <circle cx="7" cy="15" r="1.5" />
            <circle cx="13" cy="15" r="1.5" />
          </svg>
        </button>
        <Miniatura archivo={archivo} />
        <span className="min-w-0 flex-1">
          <span className="block break-words font-medium">
            <span aria-hidden="true" className="text-acero tabular-nums">
              {posicion}
              {". "}
            </span>
            {nombre}
          </span>
          <span className="block text-acero text-sm tabular-nums">
            {formatearTamano(archivo.size)}
          </span>
        </span>
      </div>
      <div className="ms-auto flex shrink-0 items-center">
        <button
          aria-label={textos.orden.subir(nombre, posicion, total)}
          className="boton px-3 text-acero hover:text-tinta"
          data-accion="subir"
          disabled={indice === 0}
          onClick={onSubir}
          type="button"
        >
          <Flecha arriba />
        </button>
        <button
          aria-label={textos.orden.bajar(nombre, posicion, total)}
          className="boton px-3 text-acero hover:text-tinta"
          data-accion="bajar"
          disabled={indice === total - 1}
          onClick={onBajar}
          type="button"
        >
          <Flecha arriba={false} />
        </button>
        <button
          aria-label={textos.subida.quitar(nombre, posicion, total)}
          className="boton px-3 text-acero hover:text-filo"
          onClick={onQuitar}
          type="button"
        >
          {textos.subida.quitarCorto}
        </button>
      </div>
    </li>
  );
}

function Flecha({ arriba }: { arriba: boolean }) {
  return (
    <svg
      aria-hidden="true"
      className={`size-5 ${arriba ? "" : "rotate-180"}`}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="2"
      viewBox="0 0 24 24"
    >
      <path d="M12 19V5M5 12l7-7 7 7" />
    </svg>
  );
}
