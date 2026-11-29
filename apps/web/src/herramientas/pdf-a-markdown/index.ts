import type { HerramientaServidor } from "../contrato";
import { AntesDeConvertir } from "./antes-de-convertir";
import { ficha } from "./ficha";

/** Sin opciones todavía: el servidor solo admite un objeto vacío. */
export type Opciones = Readonly<Record<string, never>>;

/**
 * PDF a Markdown en el servidor con PyMuPDF4LLM (modo Rápido). Devuelve
 * `documento.md` o, si el PDF tiene imágenes, `documento.zip` con el `.md` y
 * la carpeta `imagenes/`. Si deja fuera alguna imagen, el resultado lleva el
 * aviso «imagenes-omitidas».
 */
export const pdfAMarkdown: HerramientaServidor<Opciones> = {
  ficha,
  opcionesPorDefecto: {},
  Opciones: AntesDeConvertir,
};
