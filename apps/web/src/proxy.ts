import { type NextRequest, NextResponse } from "next/server";
import { herramientas } from "@/herramientas/registro";

/**
 * Antes de que Next pinte `/herramientas/<id>`: un id que no está en el
 * registro (también uno mal codificado, como `%ZZ`, que hacía fallar a Next
 * con un 500) se reescribe a una ruta fija que no existe. Así sale la página
 * 404 de la web, con su título, y Next no guarda una entrada de caché por cada
 * URL inventada (ver `docs/tareas.md`).
 *
 * El segmento se compara tal cual, sin decodificar: los ids son ASCII en
 * kebab-case y nunca van codificados. Decodificando, `%75nir` y sus miles de
 * variantes pasarían como `unir`, cada una con su entrada de caché.
 */
const IDS = new Set(herramientas.map(({ ficha }) => ficha.id as string));
const PREFIJO = "/herramientas/";
export const RUTA_NO_ENCONTRADA = "/no-encontrada";

export function idPublicado(ruta: string): boolean {
  if (!ruta.startsWith(PREFIJO)) {
    return false;
  }
  return IDS.has(ruta.slice(PREFIJO.length));
}

export function proxy(peticion: NextRequest): NextResponse {
  if (idPublicado(peticion.nextUrl.pathname)) {
    return NextResponse.next();
  }
  return NextResponse.rewrite(new URL(RUTA_NO_ENCONTRADA, peticion.url));
}

export const config = { matcher: ["/herramientas", "/herramientas/:path*"] };
