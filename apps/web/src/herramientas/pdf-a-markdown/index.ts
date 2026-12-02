import type { HerramientaServidor } from "../contrato";
import { ficha } from "./ficha";
import { type Opciones, opcionesPorDefecto } from "./opciones";
import { SelectorOpciones } from "./selector-opciones";
import { VistaPdfAMarkdown } from "./vista";

/**
 * PDF a Markdown en el servidor con PyMuPDF4LLM (modo Rápido). Devuelve
 * `documento.md` o, si se extraen imágenes, `documento.zip` con el `.md` y la
 * carpeta `imagenes-<id>/` (un id al azar en cada conversión). Con las
 * imágenes omitidas, siempre el `.md`. Si deja fuera alguna imagen, el
 * resultado lleva el aviso «imagenes-omitidas». Debajo de la descarga, la
 * vista previa y el botón de copiar.
 */
export const pdfAMarkdown: HerramientaServidor<Opciones> = {
  ficha,
  opcionesPorDefecto,
  Opciones: SelectorOpciones,
  VistaResultado: VistaPdfAMarkdown,
};
