import markdownItConOpciones, {
  type MarkdownIt,
  type StateCore,
  type StateInline,
  type Token,
} from "markdown-it";
import { RUTA_IMAGEN } from "./leer-resultado";

/**
 * Pinta para la vista previa el Markdown de PDF a Markdown. Es texto de un PDF
 * ajeno: aunque el servidor ya lo neutraliza, aquí se sanea otra vez por su
 * cuenta (ver `docs/tareas.md`, tarea 13).
 *
 * - Sin HTML crudo (`html: false`): sale como texto. Solo `<br>`, `<sup>`,
 *   `<u>` y `<mark>` (y sus cierres), sin atributos, vuelven a ser etiquetas,
 *   con una regla propia que las escribe desde una lista fija y cierra las que
 *   queden abiertas en cada bloque.
 * - Imágenes (`![](ruta)` y `![[ruta]]`) solo con las rutas que escribe el
 *   servidor y que están en el `.zip`, pintadas con su URL `blob:`. Cualquier
 *   otra sale como texto: nunca hay un `<img>` que haga una petición.
 * - Bloques de código como texto plano, sin resaltado, sin clase de lenguaje
 *   (ni mermaid ni fórmulas).
 * - Enlaces (también los automáticos de `linkify`) solo `http` y `https`, en
 *   otra pestaña y con `rel="noopener noreferrer nofollow"`; los demás quedan
 *   como su texto.
 *
 * Este módulo trae markdown-it: solo se carga con `await import()` desde la
 * vista previa.
 */

/** Cuánto se pinta como mucho; la descarga lleva el documento entero. */
export const MAXIMO_CARACTERES_VISTA = 200_000;

export interface Pintado {
  readonly html: string;
  /** Si solo se ha pintado el principio (hasta `MAXIMO_CARACTERES_VISTA`). */
  readonly recortado: boolean;
}

type EntornoVista = {
  /** Ruta en el `.zip` → URL `blob:` de la imagen. */
  readonly imagenes: ReadonlyMap<string, string>;
};

const ENLACE_PERMITIDO = /^https?:\/\//i;
const ETIQUETA = /^<(\/?)(br|sup|u|mark)>/;
const ETIQUETAS_CON_CIERRE = new Set(["sup", "u", "mark"]);
const TIPO_ETIQUETA = "etiqueta_permitida";
const REL_ENLACE = "noopener noreferrer nofollow";
/** Todas las rutas de imagen del servidor miden lo mismo (`RUTA_IMAGEN`). */
const LONGITUD_RUTA_IMAGEN = "imagenes-abc123/imagen-001.png".length;

function imagenesDe(env: unknown): ReadonlyMap<string, string> {
  const imagenes = (env as Partial<EntornoVista> | undefined)?.imagenes;
  return imagenes instanceof Map ? imagenes : new Map();
}

/** Solo las rutas del servidor que están en el `.zip`. */
function urlDeImagen(
  ruta: string | null,
  imagenes: ReadonlyMap<string, string>,
): string | undefined {
  return ruta !== null && RUTA_IMAGEN.test(ruta)
    ? imagenes.get(ruta)
    : undefined;
}

/** `<br>`, `<sup>`, `</sup>`, `<u>`, `</u>`, `<mark>` y `</mark>`, exactamente así. */
function etiquetaPermitida(state: StateInline, silent: boolean): boolean {
  if (state.src.charCodeAt(state.pos) !== 0x3c /* < */) {
    return false;
  }
  const encontrada = ETIQUETA.exec(state.src.slice(state.pos, state.pos + 7));
  if (encontrada === null) {
    return false;
  }
  const [texto, barra, nombre] = encontrada;
  const cierre = barra === "/";
  if (cierre && !ETIQUETAS_CON_CIERRE.has(nombre)) {
    return false;
  }
  if (!silent) {
    // Sin anidar (`nesting` 0): no cambia cómo markdown-it empareja el énfasis.
    const token = state.push(TIPO_ETIQUETA, nombre, 0);
    token.meta = { cierre };
  }
  state.pos += texto.length;
  return true;
}

/**
 * `![[ruta]]` de Obsidian, solo si la ruta está en el `.zip`; si no, queda
 * como texto. Mira solo los caracteres que mide una ruta válida y el `]]` justo
 * detrás, sin buscar por el resto del párrafo: el coste no crece con él.
 */
function imagenDeObsidian(state: StateInline, silent: boolean): boolean {
  const { src, pos } = state;
  if (src.charCodeAt(pos) !== 0x21 /* ! */ || !src.startsWith("![[", pos)) {
    return false;
  }
  const fin = pos + 3 + LONGITUD_RUTA_IMAGEN;
  if (!src.startsWith("]]", fin)) {
    return false;
  }
  const ruta = src.slice(pos + 3, fin);
  if (urlDeImagen(ruta, imagenesDe(state.env)) === undefined) {
    return false;
  }
  if (!silent) {
    const token = state.push("image", "img", 0);
    token.attrs = [
      ["src", ruta],
      ["alt", ""],
    ];
    token.children = [];
    token.content = "";
  }
  state.pos = fin + 2;
  return true;
}

function atributo(token: Token, nombre: string): string | null {
  const valor = token.attrGet(nombre);
  return valor === null ? null : String(valor);
}

function texto(state: StateCore, contenido: string): Token {
  const token = new state.Token("text", "", 0);
  token.content = contenido;
  return token;
}

/** Imágenes, enlaces y etiquetas de un bloque en línea, saneados. */
function sanearHijos(
  state: StateCore,
  hijos: readonly Token[],
  imagenes: ReadonlyMap<string, string>,
): Token[] {
  const salida: Token[] = [];
  const enlaces: boolean[] = [];
  const abiertas: string[] = [];
  for (const hijo of hijos) {
    if (hijo.type === "image") {
      const ruta = atributo(hijo, "src");
      const url = urlDeImagen(ruta, imagenes);
      if (url === undefined) {
        salida.push(texto(state, `![${hijo.content}](${ruta ?? ""})`));
      } else {
        hijo.attrs = [
          ["src", url],
          ["alt", atributo(hijo, "alt") ?? ""],
          ["loading", "lazy"],
          ["decoding", "async"],
        ];
        salida.push(hijo);
      }
    } else if (hijo.type === "link_open") {
      const permitido = ENLACE_PERMITIDO.test(atributo(hijo, "href") ?? "");
      enlaces.push(permitido);
      if (permitido) {
        hijo.attrSet("rel", REL_ENLACE);
        hijo.attrSet("target", "_blank");
        salida.push(hijo);
      }
    } else if (hijo.type === "link_close") {
      if (enlaces.pop() === true) {
        salida.push(hijo);
      }
    } else if (hijo.type === TIPO_ETIQUETA) {
      const cierre = (hijo.meta as { cierre: boolean }).cierre;
      if (!cierre) {
        if (ETIQUETAS_CON_CIERRE.has(hijo.tag)) {
          abiertas.push(hijo.tag);
        }
        salida.push(hijo);
      } else if (abiertas.at(-1) === hijo.tag) {
        abiertas.pop();
        salida.push(hijo);
      } else {
        // Un cierre que no cierra nada sale como texto.
        salida.push(texto(state, `</${hijo.tag}>`));
      }
    } else {
      salida.push(hijo);
    }
  }
  // Lo que quede abierto se cierra al acabar el bloque.
  for (const nombre of abiertas.reverse()) {
    const cierre = new state.Token(TIPO_ETIQUETA, nombre, 0);
    cierre.meta = { cierre: true };
    salida.push(cierre);
  }
  return salida;
}

function sanear(state: StateCore): void {
  const imagenes = imagenesDe(state.env);
  for (const token of state.tokens) {
    if (token.type === "inline" && token.children !== null) {
      token.children = sanearHijos(state, token.children, imagenes);
    }
  }
}

function crearMarkdownIt(): MarkdownIt {
  const md = markdownItConOpciones("default", {
    html: false,
    linkify: true,
    typographer: false,
    highlight: null,
  });
  // markdown-it ya rechaza `javascript:` y compañía; aquí, todavía menos. Las
  // rutas de imagen pasan para que el saneado decida si están en el `.zip`.
  md.validateLink = (url) =>
    ENLACE_PERMITIDO.test(url) || RUTA_IMAGEN.test(url);
  md.inline.ruler.before("autolink", TIPO_ETIQUETA, etiquetaPermitida);
  md.inline.ruler.before("image", "imagen_obsidian", imagenDeObsidian);
  md.core.ruler.push("sanear_navaja", sanear);

  const { escapeHtml } = md.utils;
  md.renderer.rules[TIPO_ETIQUETA] = (tokens, indice) => {
    const token = tokens[indice];
    const nombre = ETIQUETA.exec(`<${token.tag}>`)?.[2];
    if (nombre === undefined) {
      return "";
    }
    return (token.meta as { cierre: boolean }).cierre
      ? `</${nombre}>`
      : `<${nombre}>`;
  };
  const codigo = (tokens: Token[], indice: number) =>
    `<pre><code>${escapeHtml(tokens[indice].content)}</code></pre>\n`;
  md.renderer.rules.fence = codigo;
  md.renderer.rules.code_block = codigo;
  // La tabla sigue siendo tabla (para el lector de pantalla); el desplazamiento
  // horizontal lo pone un envoltorio.
  md.renderer.rules.table_open = () => '<div class="tabla"><table>\n';
  md.renderer.rules.table_close = () => "</table></div>\n";
  return md;
}

let markdownIt: MarkdownIt | undefined;

/** Recorta en un salto de línea, para no partir una línea por la mitad. */
function recortar(markdown: string): { texto: string; recortado: boolean } {
  if (markdown.length <= MAXIMO_CARACTERES_VISTA) {
    return { texto: markdown, recortado: false };
  }
  const corte = markdown.lastIndexOf("\n", MAXIMO_CARACTERES_VISTA);
  return {
    texto: markdown.slice(0, corte > 0 ? corte : MAXIMO_CARACTERES_VISTA),
    recortado: true,
  };
}

/**
 * HTML saneado del principio del Markdown. `imagenes` lleva cada ruta del
 * `.zip` a su URL `blob:`; las demás imágenes salen como texto.
 */
export function pintarMarkdown(
  markdown: string,
  imagenes: ReadonlyMap<string, string>,
): Pintado {
  markdownIt ??= crearMarkdownIt();
  const { texto: principio, recortado } = recortar(markdown);
  const entorno: EntornoVista = { imagenes };
  return { html: markdownIt.render(principio, entorno), recortado };
}
