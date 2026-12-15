import { describe, expect, it } from "vitest";
import { MAXIMO_CARACTERES_VISTA, pintarMarkdown } from "./pintar";

const RUTA = "imagenes-abc123/imagen-001.png";
const URL_BLOB = "blob:http://localhost/1234-5678";
const IMAGENES: ReadonlyMap<string, string> = new Map([[RUTA, URL_BLOB]]);

function pintar(markdown: string, imagenes = IMAGENES): string {
  return pintarMarkdown(markdown, imagenes).html;
}

describe("pintarMarkdown: HTML", () => {
  it.each([
    "<script>alert(1)</script>",
    '<img src="x.png" onerror="alert(1)">',
    '<iframe src="pagina.html"></iframe>',
    "<style>body{display:none}</style>",
    '<a href="javascript:alert(1)">x</a>',
    "<!-- comentario -->",
  ])("escapa el HTML crudo: %s", (crudo) => {
    const html = pintar(`Antes ${crudo} después\n\n${crudo}\n`);
    expect(html).toContain("&lt;");
    expect(html).not.toMatch(/<(script|img|iframe|style|a)\b/i);
    expect(html).not.toContain("<!--");
  });

  it("deja las cuatro etiquetas permitidas, sin atributos", () => {
    const html = pintar("x<sup>2</sup> <u>sub</u> <mark>marca</mark> a<br>b");
    expect(html).toContain("x<sup>2</sup>");
    expect(html).toContain("<u>sub</u>");
    expect(html).toContain("<mark>marca</mark>");
    expect(html).toContain("a<br>b");
  });

  it("escapa las etiquetas permitidas con atributos o en mayúsculas", () => {
    const html = pintar('<sup class="x">2</sup> <U>a</U> <mark onclick="x">b');
    expect(html).not.toMatch(/<(sup|u|mark)\s/i);
    expect(html).not.toContain("<U>");
    expect(html).toContain("&lt;sup class=");
  });

  it("cierra las que quedan abiertas y deja como texto los cierres sueltos", () => {
    const html = pintar("<u>abierta\n\nfin</mark> y </br>");
    expect(html).toContain("<p><u>abierta</u></p>");
    expect(html).toContain("fin&lt;/mark&gt;");
    expect(html).toContain("&lt;/br&gt;");
  });
});

describe("pintarMarkdown: imágenes", () => {
  it("pinta con su blob: una imagen del .zip, estándar y de Obsidian", () => {
    const html = pintar(`![](${RUTA})\n\n![[${RUTA}]]\n`);
    const imagenes = html.match(/<img [^>]*>/g) ?? [];
    expect(imagenes).toHaveLength(2);
    for (const imagen of imagenes) {
      expect(imagen).toContain(`src="${URL_BLOB}"`);
    }
    expect(html).not.toContain(RUTA);
  });

  it.each([
    "![](https://ejemplo.invalid/x.png)",
    "![](http://ejemplo.invalid/x.png)",
    "![](//ejemplo.invalid/x.png)",
    "![](data:image/png;base64,AAAA)",
    "![](javascript:alert(1))",
    "![](imagenes-abc123/imagen-002.png)",
    "![](imagenes/imagen-001.png)",
    "![](../imagenes-abc123/imagen-001.png)",
    "![[imagenes-abc123/imagen-002.png]]",
    "![[https://ejemplo.invalid/x.png]]",
    "![x][ref]\n\n[ref]: https://ejemplo.invalid/x.png",
  ])("una imagen que no está en el .zip no da <img>: %s", (markdown) => {
    const html = pintar(markdown);
    expect(html).not.toContain("<img");
  });

  it("sin imágenes en el .zip, ninguna ruta da <img>", () => {
    expect(pintar(`![](${RUTA})`, new Map())).not.toContain("<img");
  });
});

describe("pintarMarkdown: enlaces", () => {
  it("los enlaces http y https llevan rel y abren otra pestaña", () => {
    const html = pintar(
      "Ver https://ejemplo.invalid/a y [b](http://ejemplo.invalid/b).",
    );
    const enlaces = html.match(/<a [^>]*>/g) ?? [];
    expect(enlaces).toHaveLength(2);
    for (const enlace of enlaces) {
      expect(enlace).toContain('rel="noopener noreferrer nofollow"');
      expect(enlace).toContain('target="_blank"');
      expect(enlace).toMatch(/href="https?:\/\//);
    }
  });

  it.each([
    "[x](javascript:alert(1))",
    "<javascript:alert(1)>",
    "[x](JAVASCRIPT:alert(1))",
    "[x](data:text/html,hola)",
    "[x](vbscript:msgbox)",
    "[x](obsidian://open?vault=x)",
    "[x](file:///etc/passwd)",
    "<mailto:alguien@ejemplo.invalid>",
    "alguien@ejemplo.invalid",
    "[x](imagenes-abc123/imagen-001.png)",
    "[x](otra-nota.md)",
  ])("no da un enlace: %s", (markdown) => {
    expect(pintar(markdown)).not.toContain("<a");
  });
});

describe("pintarMarkdown: código", () => {
  it("los bloques salen como texto plano, sin clase de lenguaje", () => {
    const html = pintar(
      "```mermaid\ngraph TD; A-->B;\n<script>x</script>\n```\n\n```dataviewjs\ndv.x()\n```\n\n    sangrado <b>\n",
    );
    expect(html).not.toContain("class=");
    expect(html).toContain("<pre><code>graph TD; A--&gt;B;\n&lt;script&gt;");
    expect(html).toContain("<pre><code>dv.x()\n</code></pre>");
    expect(html).toContain("<pre><code>sangrado &lt;b&gt;\n</code></pre>");
  });

  it("las fórmulas quedan como texto", () => {
    const html = pintar("$$x^2$$ y $y$");
    expect(html).toContain("$$x^2$$ y $y$");
  });
});

describe("pintarMarkdown: documentos grandes", () => {
  it("pinta solo el principio, cortando en un salto de línea", () => {
    const linea = `${"a".repeat(99)}\n`;
    const markdown = `${linea.repeat(MAXIMO_CARACTERES_VISTA / linea.length + 50)}FINAL`;
    const pintado = pintarMarkdown(markdown, IMAGENES);
    expect(pintado.recortado).toBe(true);
    expect(pintado.html).not.toContain("FINAL");
    expect(pintado.html).not.toMatch(/a{100}/);
  });

  it("un documento corto sale entero", () => {
    const pintado = pintarMarkdown("# Hola\n\nFINAL\n", IMAGENES);
    expect(pintado.recortado).toBe(false);
    expect(pintado.html).toContain("FINAL");
  });

  it("pinta los títulos, las listas y las tablas de PyMuPDF4LLM", () => {
    const html = pintar(
      "# Título\n\n- uno\n- dos\n\n|Mes|Nota\\|extra|\n|---|---|\n|Enero|1|\n",
    );
    expect(html).toContain("<h1>Título</h1>");
    expect(html).toContain("<li>uno</li>");
    expect(html).toContain("<td>Enero</td>");
    expect(html).toContain("<th>Nota|extra</th>");
  });

  it("el texto escapado por el servidor sale como texto", () => {
    const html = pintar(
      "!\\[\\[secreto.png]] y \\[x](https://ejemplo.invalid)",
    );
    expect(html).not.toContain("<img");
    expect(html).toContain("![[secreto.png]]");
  });
});

describe("pintarMarkdown: forma de la salida", () => {
  it("la tabla sigue siendo tabla, dentro de un envoltorio que desplaza", () => {
    const html = pintar("|a|b|\n|---|---|\n|1|2|\n");
    expect(html).toContain('<div class="tabla"><table>');
    expect(html).toContain("</table></div>");
  });

  it("las imágenes cargan en diferido", () => {
    expect(pintar(`![](${RUTA})`)).toContain(
      `<img src="${URL_BLOB}" alt="" loading="lazy" decoding="async">`,
    );
  });

  it.each([
    `![[${RUTA}x]]`,
    `![[x${RUTA}]]`,
    `![[${RUTA} ]]`,
    `![[${RUTA}]`,
    `![[${"a".repeat(5000)}]]`,
  ])("![[...]] solo con la ruta exacta y ]] justo detrás: %s", (markdown) => {
    expect(pintar(markdown)).not.toContain("<img");
  });

  it("muchos ![[ sin cerrar no tardan más de la cuenta", () => {
    const inicio = performance.now();
    pintar(`${"![[".repeat(20_000)} fin`);
    expect(performance.now() - inicio).toBeLessThan(2000);
  });
});
