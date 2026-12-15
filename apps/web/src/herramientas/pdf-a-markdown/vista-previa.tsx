"use client";

import { useEffect, useState } from "react";
import { textos } from "@/textos/es";
import type { PropiedadesVistaResultado } from "../contrato";
import { leerResultado } from "./leer-resultado";

type Estado =
  | { readonly fase: "leyendo" }
  | {
      readonly fase: "lista";
      readonly html: string;
      /** Si solo se pinta el principio, hasta cuántos caracteres. */
      readonly recortadoA: number | null;
      readonly markdown: string;
      readonly conImagenes: boolean;
    }
  | { readonly fase: "fallo" };

/** El aviso del botón de copiar, con un número para que se lea aunque se repita. */
interface AvisoCopia {
  readonly texto: string;
  readonly numero: number;
}

const LEYENDO: Estado = { fase: "leyendo" };
const SIN_AVISO: AvisoCopia = { texto: "", numero: 0 };

/**
 * Vista previa del Markdown del resultado y botón para copiarlo. Lee el mismo
 * `Blob` que se descarga (el `.md`, o el `.md` y las imágenes del `.zip`), sin
 * pedir nada a la red. Las imágenes se sirven como URL `blob:`, que se liberan
 * al desmontar. markdown-it se carga aquí, con `import()`, y solo al llegar un
 * resultado.
 *
 * Si algo no cuadra (un `.zip` que no es como los del servidor, sin memoria),
 * dice que no se puede mostrar: la descarga de arriba sigue funcionando.
 */
export function VistaPrevia({ resultado }: PropiedadesVistaResultado) {
  const [estado, setEstado] = useState<Estado>(LEYENDO);
  const [aviso, setAviso] = useState(SIN_AVISO);
  const datos = resultado.datos;

  useEffect(() => {
    let vigente = true;
    const urls: string[] = [];
    setEstado(LEYENDO);
    setAviso(SIN_AVISO);
    (async () => {
      try {
        const [contenido, { pintarMarkdown, MAXIMO_CARACTERES_VISTA }] =
          await Promise.all([leerResultado(datos), import("./pintar")]);
        if (!vigente) {
          return;
        }
        const imagenes = new Map<string, string>();
        for (const [ruta, imagen] of contenido.imagenes) {
          const url = URL.createObjectURL(imagen);
          urls.push(url);
          imagenes.set(ruta, url);
        }
        const { html, recortado } = pintarMarkdown(
          contenido.markdown,
          imagenes,
        );
        setEstado({
          fase: "lista",
          html,
          recortadoA: recortado ? MAXIMO_CARACTERES_VISTA : null,
          markdown: contenido.markdown,
          conImagenes: imagenes.size > 0,
        });
      } catch {
        if (vigente) {
          setEstado({ fase: "fallo" });
        }
      }
    })();
    return () => {
      vigente = false;
      for (const url of urls) {
        URL.revokeObjectURL(url);
      }
    };
  }, [datos]);

  async function copiar(markdown: string) {
    let texto: string = textos.vistaMarkdown.copiado;
    try {
      // Sin portapapeles (contexto no seguro, permiso denegado), falla igual.
      await navigator.clipboard.writeText(markdown);
    } catch {
      texto = textos.vistaMarkdown.errorCopiar;
    }
    setAviso((previo) => ({ texto, numero: previo.numero + 1 }));
  }

  const textosVista = textos.vistaMarkdown;
  return (
    <section className="flex flex-col gap-3 border-linea border-t pt-4">
      <h3 className="font-semibold text-lg">{textosVista.titulo}</h3>
      {estado.fase === "leyendo" ? (
        <p className="text-acero text-sm" role="status">
          {textosVista.preparando}
        </p>
      ) : null}
      {estado.fase === "fallo" ? (
        <p className="rounded-lg border border-linea bg-fondo p-3">
          {textosVista.noDisponible}
        </p>
      ) : null}
      {estado.fase === "lista" ? (
        <>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <button
              className="boton boton-secundario"
              onClick={() => copiar(estado.markdown)}
              type="button"
            >
              {textosVista.copiar}
            </button>
            {estado.conImagenes ? (
              <p className="text-acero text-sm">
                {textosVista.sinImagenesAlCopiar}
              </p>
            ) : null}
          </div>
          <p aria-live="polite" className="text-sm" role="status">
            <span key={aviso.numero}>{aviso.texto}</span>
          </p>
          {estado.recortadoA === null ? null : (
            <p className="text-acero text-sm">
              {textosVista.recortada(
                new Intl.NumberFormat("es-ES").format(estado.recortadoA),
              )}
            </p>
          )}
          {/* Una `section` con nombre es una región (`role="region"`). */}
          <section
            aria-label={textosVista.contenido}
            className="vista-markdown max-h-[36rem] overflow-auto rounded-lg border border-linea bg-papel p-4"
            // biome-ignore lint/security/noDangerouslySetInnerHtml: es el HTML de `pintar.ts`, saneado allí (sin HTML crudo salvo cuatro etiquetas sin atributos, imágenes solo `blob:` del `.zip` y enlaces solo http y https).
            dangerouslySetInnerHTML={{ __html: estado.html }}
            // biome-ignore lint/a11y/noNoninteractiveTabindex: es una caja con desplazamiento propio; sin `tabIndex`, quien usa el teclado no puede desplazarla (axe, «scrollable-region-focusable»).
            tabIndex={0}
          />
        </>
      ) : null}
    </section>
  );
}
