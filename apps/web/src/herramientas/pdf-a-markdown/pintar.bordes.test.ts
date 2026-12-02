import { describe, expect, it } from "vitest";
import { MAXIMO_CARACTERES_VISTA, pintarMarkdown } from "./pintar";

/**
 * Intentos de colar HTML, imágenes o enlaces en la vista previa (ver
 * `docs/tareas.md`, «Para la tarea 13»). El Markdown de estas pruebas no ha
 * pasado por el servidor: la vista previa tiene que sanearlo por su cuenta.
 */

const RUTA = "imagenes-abc123/imagen-001.png";
const RUTA_JPG = "imagenes-abc123/imagen-002.jpg";
const URL_BLOB = "blob:http://localhost/1234-5678";
const URL_BLOB_JPG = "blob:http://localhost/9999-0000";
const IMAGENES: ReadonlyMap<string, string> = new Map([
  [RUTA, URL_BLOB],
  [RUTA_JPG, URL_BLOB_JPG],
]);

/** Los atributos de carga que el saneado pone a cada `<img>`. */
const CARGA = 'loading="lazy" decoding="async"';

function pintar(markdown: string, imagenes = IMAGENES): string {
  return pintarMarkdown(markdown, imagenes).html;
}

/** Todas las etiquetas de apertura del HTML pintado, en minúsculas. */
function etiquetas(html: string): string[] {
  return [...html.matchAll(/<([a-zA-Z][a-zA-Z0-9]*)/g)].map((m) =>
    m[1].toLowerCase(),
  );
}

/** Las que puede generar el pintado: Markdown normal y las cuatro permitidas. */
const PERMITIDAS = new Set([
  "p",
  "h1",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "em",
  "strong",
  "s",
  "code",
  "pre",
  "blockquote",
  "ul",
  "ol",
  "li",
  "hr",
  // Solo como envoltorio de las tablas (`<div class="tabla">`, abajo).
  "div",
  "table",
  "thead",
  "tbody",
  "tr",
  "th",
  "td",
  "a",
  "img",
  "br",
  "sup",
  "u",
  "mark",
]);

/** Ninguna etiqueta fuera de la lista y ningún atributo peligroso. */
function sinNadaActivo(html: string) {
  for (const etiqueta of etiquetas(html)) {
    expect(PERMITIDAS.has(etiqueta), `etiqueta <${etiqueta}>`).toBe(true);
  }
  // Ningún manejador de eventos ni atributo `style`/`class` dentro de una
  // etiqueta (sin mirar dentro de los valores entre comillas, ya escapados).
  // El envoltorio de las tablas es la única etiqueta con `class`, y fija.
  const sinEnvoltorio = html.replaceAll(
    '<div class="tabla"><table>',
    "<table>",
  );
  expect(sinEnvoltorio).not.toContain("<div");
  const sinValores = sinEnvoltorio.replace(/"[^"]*"/g, '""');
  expect(sinValores).not.toMatch(/<[^>]*\s(on[a-z]+|style|class|srcset)=/i);
  // Cada `<img>` lleva una URL `blob:` y nada más que `src`, `alt`,
  // `loading` y `decoding`.
  for (const img of html.match(/<img\b[^>]*>/gi) ?? []) {
    expect(img).toMatch(
      /^<img src="blob:[^"]*" alt="[^"]*" loading="lazy" decoding="async">$/,
    );
  }
  // Cada `<a>` va a http o https, con `rel` y en otra pestaña.
  for (const a of html.match(/<a\b[^>]*>/gi) ?? []) {
    expect(a).toMatch(/^<a href="https?:\/\/[^"]*"/i);
    expect(a).toContain('rel="noopener noreferrer nofollow"');
    expect(a).toContain('target="_blank"');
  }
  // Las etiquetas permitidas sin atributos ni barras.
  expect(html).not.toMatch(/<(br|sup|u|mark)[\s/][^>]*>/i);
}

describe("pintarMarkdown: variantes del HTML crudo", () => {
  it.each([
    "<br onload=alert(1)>",
    '<br onload="alert(1)">',
    "<BR>",
    "<Br>",
    "<br/>",
    "<br />",
    "<sup/>",
    "<sup >2</sup >",
    "<mark class>x</mark>",
    '<mark class="x">x</mark>',
    "<u\tonmouseover=alert(1)>x</u>",
    "<u\nonmouseover=alert(1)>x</u>",
    "<SUP>2</SUP>",
    "<supx>2</supx>",
    "<b>negrita</b>",
    "<svg onload=alert(1)>",
    "<math><mi>x</mi></math>",
    "<details open ontoggle=alert(1)>",
    "<a href=javascript:alert(1)>x</a>",
    "<object data=x>",
    "<base href=https://ejemplo.invalid/>",
    "<meta http-equiv=refresh content=0;url=https://ejemplo.invalid>",
    "<link rel=stylesheet href=https://ejemplo.invalid/x.css>",
    "<form action=https://ejemplo.invalid><input>",
    "<template><img src=x onerror=alert(1)></template>",
    "<![CDATA[<img src=x onerror=alert(1)>]]>",
    "<?php echo 1 ?>",
    "&lt;script&gt;alert(1)&lt;/script&gt;",
    "&#60;img src=x onerror=alert(1)&#62;",
  ])("no deja nada activo: %s", (crudo) => {
    // En línea, en su propio bloque, en una tabla, en una lista y en una cita.
    const markdown = [
      `Antes ${crudo} después`,
      "",
      crudo,
      "",
      `|a|b|\n|---|---|\n|${crudo}|x|`,
      "",
      `- ${crudo}`,
      "",
      `> ${crudo}`,
      "",
      `# ${crudo}`,
    ].join("\n");
    sinNadaActivo(pintar(markdown));
  });

  it.each([
    "&lt;mark>x&lt;/mark>",
    "&#60;sup&#62;2&#60;/sup&#62;",
    "\\<br>",
    "\\<mark>x\\</mark>",
  ])(
    "una etiqueta permitida escapada o con entidades sale como texto: %s",
    (md) => {
      const html = pintar(md);
      expect(html).not.toMatch(/<(br|sup|u|mark)>/);
      expect(html).toContain("&lt;");
    },
  );

  it("un `<br>` en el texto alternativo de una imagen no sale como etiqueta", () => {
    const html = pintar(`![a<br>b<script>](${RUTA})`);
    sinNadaActivo(html);
    expect(html).not.toContain("<script");
  });

  it("las etiquetas permitidas mal anidadas siguen equilibradas", () => {
    const html = pintar("<sup><u>x</sup></u> y <mark>sin cerrar\n\n</u></u>");
    const abiertas = (nombre: string) =>
      (html.match(new RegExp(`<${nombre}>`, "g")) ?? []).length;
    const cerradas = (nombre: string) =>
      (html.match(new RegExp(`</${nombre}>`, "g")) ?? []).length;
    for (const nombre of ["sup", "u", "mark"]) {
      expect(abiertas(nombre), nombre).toBe(cerradas(nombre));
    }
    sinNadaActivo(html);
  });

  it("una etiqueta permitida no se abre en una celda y se cierra en otra", () => {
    const html = pintar("|a|b|\n|---|---|\n|<mark>x|y</mark>|\n");
    expect(html).toContain("<td><mark>x</mark></td>");
    expect(html).toContain("<td>y&lt;/mark&gt;</td>");
  });
});

describe("pintarMarkdown: imágenes raras", () => {
  it.each([
    // Remotas y otros esquemas.
    "![](https://ejemplo.invalid/imagenes-abc123/imagen-001.png)",
    "![](HTTPS://ejemplo.invalid/x.png)",
    "![](ftp://ejemplo.invalid/x.png)",
    "![](file:///C:/imagenes-abc123/imagen-001.png)",
    "![](blob:http://localhost/1234-5678)",
    "![](data:image/svg+xml,<svg onload=alert(1)>)",
    "![](data:image/png;base64,iVBORw0KGgo=)",
    "![](DATA:image/png;base64,AAAA)",
    "![](<data:image/png;base64,AAAA>)",
    "![](&#100;ata:image/png;base64,AAAA)",
    // Rutas casi permitidas.
    "![](imagenes-abc123/imagen-001.png?x=1)",
    "![](imagenes-abc123/imagen-001.png#x)",
    "![](./imagenes-abc123/imagen-001.png)",
    "![](/imagenes-abc123/imagen-001.png)",
    "![](imagenes-abc123\\imagen-001.png)",
    "![](imagenes-abc123/imagen-001.PNG)",
    "![](IMAGENES-abc123/imagen-001.png)",
    "![](imagenes-abc12/imagen-001.png)",
    "![](imagenes-abc1234/imagen-001.png)",
    "![](imagenes-abc123/imagen-0001.png)",
    "![](imagenes-abc123/imagen-001.jpeg)",
    "![](imagenes-abc123/imagen-001.svg)",
    "![](imagenes-abc123/imagen-001.png%00)",
    "![](imagenes-abc123%2Fimagen-001.png)",
    "![](imagenes-zzz999/imagen-001.png)",
    "![](imagenes-abc123/imagen-001.jpg)",
    // Obsidian con rutas raras, tamaño o alias.
    "![[imagenes-abc123/imagen-001.png|100]]",
    "![[imagenes-abc123/imagen-001.png|100x200]]",
    "![[imagenes-abc123/imagen-001.png#x]]",
    "![[ imagenes-abc123/imagen-001.png]]",
    "![[imagenes-abc123/imagen-001.png ]]",
    "![[imagenes-abc123/imagen-001.png\n]]",
    "![[../imagenes-abc123/imagen-001.png]]",
    "![[imagenes-abc123/imagen-001]]",
    "![[imagen-001.png]]",
    "![[nota]]",
    "![[]]",
    "![[data:image/png;base64,AAAA]]",
    "![[javascript:alert(1)]]",
    "!\\[\\[imagenes-abc123/imagen-001.png]]",
    "\\![[imagenes-abc123/imagen-002.png]]x",
    // Referencias.
    "![x][r]\n\n[r]: data:image/png;base64,AAAA",
    "![x][r]\n\n[r]: imagenes-abc123/imagen-009.png",
    "![x]\n\n[x]: https://ejemplo.invalid/x.png",
  ])("no da un <img> que no sea del .zip: %s", (markdown) => {
    const html = pintar(markdown);
    sinNadaActivo(html);
    // La única forma de tener un <img> es una ruta exacta del .zip.
    for (const img of html.match(/<img\b[^>]*>/g) ?? []) {
      expect([URL_BLOB, URL_BLOB_JPG]).toContain(
        /src="([^"]*)"/.exec(img)?.[1],
      );
    }
    expect(html).not.toMatch(/src="(?!blob:)/);
  });

  it("una ruta escapada en Obsidian (`\\![[…]]`) no da imagen", () => {
    const html = pintar(`\\![[${RUTA}]]`);
    expect(html).not.toContain("<img");
  });

  it("una referencia a una ruta del .zip da la imagen con su blob:", () => {
    const html = pintar(`![x][r]\n\n[r]: ${RUTA}\n`);
    expect(html).toContain(`<img src="${URL_BLOB}" alt="x" ${CARGA}>`);
  });

  it("el título de una imagen del .zip no sale como atributo", () => {
    const html = pintar(`![a](${RUTA} "t\\" onerror=\\"alert(1)")`);
    expect(html).toContain(`<img src="${URL_BLOB}" alt="a" ${CARGA}>`);
    sinNadaActivo(html);
  });

  it("el texto alternativo con comillas no rompe el atributo", () => {
    const html = pintar(`!["onerror="alert(1)](${RUTA})`);
    expect(html).toContain('alt="&quot;onerror=&quot;alert(1)"');
    sinNadaActivo(html);
  });

  it("cada tipo de imagen usa su propia URL blob:", () => {
    const html = pintar(`![[${RUTA}]] ![](${RUTA_JPG})`);
    expect(html).toContain(`src="${URL_BLOB}"`);
    expect(html).toContain(`src="${URL_BLOB_JPG}"`);
  });

  it("una ruta del .zip dentro de un bloque de código no da imagen", () => {
    const html = pintar(
      `\`\`\`\n![](${RUTA})\n![[${RUTA}]]\n\`\`\`\n\n\`![[${RUTA}]]\`\n\n    ![](${RUTA})\n`,
    );
    expect(html).not.toContain("<img");
  });

  it("un mapa de imágenes con claves fuera de la regla no sirve para nada", () => {
    const html = pintar(
      "![](https://ejemplo.invalid/x.png) ![[otra.png]]",
      new Map([
        ["https://ejemplo.invalid/x.png", URL_BLOB],
        ["otra.png", URL_BLOB],
      ]),
    );
    expect(html).not.toContain("<img");
  });
});

describe("pintarMarkdown: enlaces raros", () => {
  it.each([
    "[x](javascript:alert(1))",
    "[x](JaVaScRiPt:alert(1))",
    "[x]( javascript:alert(1))",
    "[x](<javascript:alert(1)>)",
    "[x](&#106;avascript:alert(1))",
    "[x](&#x6A;avascript:alert(1))",
    "[x](java&#115;cript:alert(1))",
    "[x](javascript&colon;alert(1))",
    "[x](java%73cript:alert(1))",
    "[x](\\javascript:alert(1))",
    "[x](vbscript:msgbox(1))",
    "[x](VBSCRIPT:msgbox(1))",
    "[x](data:text/html;base64,PHNjcmlwdD4=)",
    "[x](Data:text/html,x)",
    "[x](file:///C:/Windows/win.ini)",
    "[x](FILE://servidor/recurso)",
    "[x](//ejemplo.invalid)",
    "[x](https:ejemplo.invalid)",
    "[x](http:/ejemplo.invalid)",
    "[x](ftp://ejemplo.invalid)",
    "[x](#ancla)",
    "[x](?q=1)",
    "[x]\n\n[x]: javascript:alert(1)",
    "[x][r]\n\n[r]: <javascript:alert(1)>",
    "[x][r]\n\n[r]: &#106;avascript:alert(1)",
    "[x][r]\n\n[r]: data:text/html,x",
    "<javascript:alert(1)>",
    "<JAVASCRIPT:alert(1)>",
    "<vbscript:msgbox(1)>",
    "<data:text/html,x>",
    "<file:///etc/passwd>",
    "<ftp://ejemplo.invalid>",
    "ftp://ejemplo.invalid/x",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "mailto:alguien@ejemplo.invalid",
  ])("no da un enlace: %s", (markdown) => {
    const html = pintar(markdown);
    expect(html).not.toContain("<a");
    sinNadaActivo(html);
  });

  it.each([
    "https://ejemplo.invalid/a",
    "<https://ejemplo.invalid/b>",
    "<HTTPS://EJEMPLO.INVALID/c>",
    "[x](HTTPS://ejemplo.invalid/d)",
    "[x][r]\n\n[r]: https://ejemplo.invalid/e",
  ])("los enlaces http y https salen con rel y otra pestaña: %s", (md) => {
    const html = pintar(md);
    expect(html).toMatch(/<a href="https?:\/\//i);
    sinNadaActivo(html);
  });

  it("un enlace http con comillas o HTML en la URL no rompe el atributo", () => {
    const html = pintar(
      '[x](https://ejemplo.invalid/"onmouseover="alert(1)) y https://ejemplo.invalid/<script>',
    );
    sinNadaActivo(html);
    expect(html).not.toContain("<script");
  });

  it("el título de un enlace con HTML queda escapado", () => {
    const html = pintar('[x](https://ejemplo.invalid "<img src=x onerror=1>")');
    sinNadaActivo(html);
  });

  it("un enlace no permitido no se lleva el texto de dentro", () => {
    const html = pintar(`[**negrita** y ![](${RUTA})](imagenes-abc123/x.png)`);
    expect(html).not.toContain("<a");
    expect(html).toContain("<strong>negrita</strong>");
  });
});

describe("pintarMarkdown: código y fórmulas", () => {
  it.each([
    "mermaid",
    "math",
    "latex",
    "dataview",
    "dataviewjs",
    "html",
    "js",
    'js" onload="x',
    "mermaid {init: {}}",
  ])("un bloque ```%s sale como texto plano, sin clase", (lenguaje) => {
    const html = pintar(`\`\`\`${lenguaje}\n<b>x</b>\n\`\`\`\n`);
    expect(html).toBe("<pre><code>&lt;b&gt;x&lt;/b&gt;\n</code></pre>\n");
  });

  it("un bloque con tildes también sale como texto plano", () => {
    const html = pintar("~~~mermaid\ngraph TD; A-->B;\n~~~\n");
    expect(html).toBe("<pre><code>graph TD; A--&gt;B;\n</code></pre>\n");
  });

  it("el código en línea escapa el HTML", () => {
    const html = pintar("`<img src=x onerror=alert(1)>`");
    expect(html).toContain("<code>&lt;img src=x onerror=alert(1)&gt;</code>");
    sinNadaActivo(html);
  });
});

describe("pintarMarkdown: documentos hostiles", () => {
  it("un documento recortado justo en una etiqueta abierta sigue equilibrado", () => {
    const relleno = "a".repeat(MAXIMO_CARACTERES_VISTA - 10);
    const html = pintarMarkdown(`${relleno}<mark>${"b".repeat(100)}`, IMAGENES);
    expect(html.recortado).toBe(true);
    expect((html.html.match(/<mark>/g) ?? []).length).toBe(
      (html.html.match(/<\/mark>/g) ?? []).length,
    );
  });

  // Un párrafo hecho solo de `![[` sin cerrar: cada intento busca `]]` hasta
  // el final del párrafo. Con el tope de la vista (200 000 caracteres) no
  // debería tardar más que un documento normal.
  it("un párrafo lleno de `![[` sin cerrar no bloquea la vista", () => {
    const markdown = "![[".repeat(Math.floor(MAXIMO_CARACTERES_VISTA / 3));
    const inicio = performance.now();
    pintarMarkdown(markdown, IMAGENES);
    expect(performance.now() - inicio).toBeLessThan(4000);
  });

  it("un párrafo lleno de `![[` con un `]]` al final no bloquea la vista", () => {
    const markdown = `${"![[".repeat(Math.floor(MAXIMO_CARACTERES_VISTA / 3) - 1)}]]`;
    const inicio = performance.now();
    pintarMarkdown(markdown, IMAGENES);
    expect(performance.now() - inicio).toBeLessThan(4000);
  });

  it("muchas etiquetas abiertas sin cerrar no bloquean la vista", () => {
    const markdown = "<mark><sup><u>".repeat(10_000);
    const inicio = performance.now();
    const { html } = pintarMarkdown(markdown, IMAGENES);
    expect(performance.now() - inicio).toBeLessThan(4000);
    expect((html.match(/<mark>/g) ?? []).length).toBe(
      (html.match(/<\/mark>/g) ?? []).length,
    );
  });

  it("muchos corchetes y enlaces anidados no bloquean la vista", () => {
    const markdown = `${"[".repeat(50_000)}x${"](https://ejemplo.invalid)".repeat(2_000)}`;
    const inicio = performance.now();
    pintarMarkdown(markdown, IMAGENES);
    expect(performance.now() - inicio).toBeLessThan(4000);
  });
});
