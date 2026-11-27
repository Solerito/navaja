/** Niveles de compresión: los mismos literales que `Nivel` en el servidor. */
export const NIVELES = ["baja", "media", "alta"] as const;

export type Nivel = (typeof NIVELES)[number];

export interface Opciones {
  readonly nivel: Nivel;
}

export const opcionesPorDefecto: Opciones = { nivel: "media" };
