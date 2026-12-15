/** Qué hacer con las imágenes: los mismos literales que `Imagenes` en el servidor. */
export const IMAGENES = ["incluir", "omitir"] as const;

/** Cómo se enlazan las imágenes: los mismos literales que `Enlaces` en el servidor. */
export const ENLACES = ["estandar", "obsidian"] as const;

export type Imagenes = (typeof IMAGENES)[number];
export type Enlaces = (typeof ENLACES)[number];

export interface Opciones {
  readonly imagenes: Imagenes;
  readonly enlaces: Enlaces;
}

export const opcionesPorDefecto: Opciones = {
  imagenes: "incluir",
  enlaces: "estandar",
};
