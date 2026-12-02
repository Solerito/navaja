import { execFile } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { promisify } from "node:util";
import { afterEach, describe, expect, it } from "vitest";

/**
 * Propiedades de `infra/` y de la imagen de la web que no se ven sin Docker:
 * qué se publica, el endurecimiento de los contenedores, que nada se guarda en
 * disco ni en registros de acceso y que los puertos encajan entre archivos.
 * También la CI (`.github/workflows/ci.yml`): permisos, acciones fijadas y que
 * sus versiones e imágenes cuadran con los Dockerfile y compose.
 * Los YAML se leen con búsquedas por sangría, sin librería: bastan para estos
 * archivos (sangría de dos espacios). Los bloques `run: |` de la CI quedan
 * dentro de su clave por sangría y se leen aparte, sobre el texto original.
 * Una prueba exige que ci.yml no use nada que esa lectura entienda mal
 * (claves entre comillas, mapeos de flujo, anclas, valores en varias líneas).
 */

const RAIZ = join(import.meta.dirname, "../../..");
const leer = (ruta: string) => readFileSync(join(RAIZ, ruta), "utf8");

/** Líneas sin comentarios (`#` al principio o tras un espacio) ni vacías. */
function lineasYaml(texto: string): string[] {
  return texto
    .split("\n")
    .map((linea) => linea.replace(/(^|\s)#.*$/, "").trimEnd())
    .filter((linea) => linea.trim() !== "");
}

const sangria = (linea: string) => linea.length - linea.trimStart().length;

/** Claves con exactamente `nivel` espacios y las líneas de cada una (la suya incluida). */
function hijos(lineas: string[], nivel: number): Map<string, string[]> {
  const mapa = new Map<string, string[]>();
  let actual: string[] | undefined;
  for (const linea of lineas) {
    const n = sangria(linea);
    const clave = n === nivel ? /^\s*([\w.<-]+):/.exec(linea)?.[1] : undefined;
    if (clave) {
      actual = [linea];
      mapa.set(clave, actual);
    } else if (n > nivel && actual) {
      actual.push(linea);
    } else {
      actual = undefined;
    }
  }
  return mapa;
}

interface Compose {
  /** Claves de primer nivel (`services`, `networks`, anclas `x-*`...). */
  raiz: Map<string, string[]>;
  /** Servicio → sus claves (`image`, `ports`...). */
  servicios: Map<string, Map<string, string[]>>;
}

function compose(ruta: string): Compose {
  const raiz = hijos(lineasYaml(leer(ruta)), 0);
  const servicios = new Map<string, Map<string, string[]>>();
  const bloque = raiz.get("services")?.slice(1) ?? [];
  for (const [nombre, lineas] of hijos(bloque, 2)) {
    servicios.set(nombre, hijos(lineas.slice(1), 4));
  }
  return { raiz, servicios };
}

/** El valor de una clave: lo que va tras los dos puntos y las líneas de debajo. */
function valor(lineas: string[] | undefined): string | undefined {
  if (!lineas) return undefined;
  const enLinea = lineas[0].slice(lineas[0].indexOf(":") + 1).trim();
  return [enLinea, ...lineas.slice(1).map((l) => l.trim())]
    .filter(Boolean)
    .join("\n");
}

/** Valor efectivo de `clave` en un servicio, siguiendo `<<: *ancla`. */
function efectivo(
  { raiz, servicios }: Compose,
  servicio: string,
  clave: string,
): string | undefined {
  const propio = servicios.get(servicio);
  if (!propio) throw new Error(`No existe el servicio ${servicio}`);
  if (propio.has(clave)) return valor(propio.get(clave));
  const ancla = /^\*([\w-]+)$/.exec(valor(propio.get("<<")) ?? "")?.[1];
  if (!ancla) return undefined;
  const definicion = [...raiz.values()].find((l) => l[0].includes(`&${ancla}`));
  if (!definicion) throw new Error(`No existe el ancla ${ancla}`);
  return valor(hijos(definicion.slice(1), 2).get(clave));
}

/** Instrucciones de un Dockerfile, sin comentarios y con las líneas `\` unidas. */
function instruccionesDockerfile(
  ruta: string,
): { nombre: string; args: string }[] {
  const unidas = leer(ruta)
    .split("\n")
    .filter((l) => !l.trimStart().startsWith("#"))
    .join("\n")
    .replace(/\\\n/g, " ");
  return unidas
    .split("\n")
    .filter((l) => l.trim())
    .map((l) => {
      const [nombre, ...resto] = l.trim().split(/\s+/);
      return { nombre: nombre.toUpperCase(), args: resto.join(" ") };
    });
}

/** Instrucciones de la última etapa de un Dockerfile, sin comentarios. */
function etapaFinal(ruta: string): { nombre: string; args: string }[] {
  const instrucciones = instruccionesDockerfile(ruta);
  const desde = instrucciones.findLastIndex((i) => i.nombre === "FROM");
  return instrucciones.slice(desde);
}

const SERVICIOS = ["proxy", "web", "api"];
const base = compose("infra/compose.yaml");
const local = compose("infra/compose.override.yaml");
const produccion = compose("infra/compose.prod.yaml");
const ARCHIVOS = {
  "compose.yaml": base,
  "compose.override.yaml": local,
  "compose.prod.yaml": produccion,
};
const caddy = leer("infra/Caddyfile")
  .split("\n")
  .map((l) => l.replace(/(^|\s)#.*$/, ""))
  .join("\n");

describe("compose: puertos publicados", () => {
  it("la base y producción no publican ningún puerto", () => {
    for (const { servicios } of [base, produccion]) {
      for (const claves of servicios.values()) {
        expect(claves.has("ports")).toBe(false);
        expect(valor(claves.get("network_mode"))).not.toBe("host");
      }
    }
  });

  it("en local solo publica el proxy, y solo en 127.0.0.1", () => {
    const conPuertos = [...local.servicios]
      .filter(([, claves]) => claves.has("ports"))
      .map(([nombre]) => nombre);
    expect(conPuertos).toEqual(["proxy"]);
    const puertos = (valor(local.servicios.get("proxy")?.get("ports")) ?? "")
      .split("\n")
      .filter(Boolean);
    expect(puertos.length).toBeGreaterThan(0);
    for (const puerto of puertos) {
      expect(puerto).toMatch(/^- "127\.0\.0\.1:\d+:\d+"$/);
    }
  });
});

describe("compose: endurecimiento", () => {
  it.each(SERVICIOS)(
    "%s: disco de solo lectura, sin capacidades y sin ganar privilegios",
    (servicio) => {
      expect(efectivo(base, servicio, "read_only")).toBe("true");
      expect(efectivo(base, servicio, "cap_drop")).toBe("[ALL]");
      expect(efectivo(base, servicio, "security_opt")).toContain(
        "no-new-privileges:true",
      );
    },
  );

  it("ningún archivo devuelve capacidades ni privilegios", () => {
    for (const { servicios } of Object.values(ARCHIVOS)) {
      for (const claves of servicios.values()) {
        expect(claves.has("cap_add")).toBe(false);
        expect(claves.has("privileged")).toBe(false);
        // Ni local ni producción pueden reabrir el disco ni cambiar el usuario.
        if (servicios !== base.servicios) {
          expect(claves.has("read_only")).toBe(false);
          expect(claves.has("user")).toBe(false);
          expect(claves.has("<<")).toBe(false);
        }
      }
    }
  });

  it("el proxy no corre como root", () => {
    const usuario = efectivo(base, "proxy", "user")?.replaceAll('"', "");
    expect(usuario).toBeDefined();
    expect(["0", "root"]).not.toContain(usuario?.split(":")[0]);
  });

  it("la web no corre como root", () => {
    const usuarios = etapaFinal("apps/web/Dockerfile").filter(
      (i) => i.nombre === "USER",
    );
    expect(usuarios.length).toBeGreaterThan(0);
    const usuario = usuarios.at(-1)?.args.split(":")[0];
    expect(["0", "root"]).not.toContain(usuario);
  });

  it("web y api solo están en la red interna, que no tiene salida", () => {
    expect(
      valor(hijos(base.raiz.get("networks") ?? [], 2).get("interna")),
    ).toBe("internal: true");
    expect(efectivo(base, "web", "networks")).toBe("[interna]");
    expect(efectivo(base, "api", "networks")).toBe("[interna]");
    for (const { servicios } of [local, produccion]) {
      expect(servicios.get("web")?.has("networks")).toBe(false);
      expect(servicios.get("api")?.has("networks")).toBe(false);
    }
  });
});

describe("compose: nada en disco", () => {
  it.each(SERVICIOS)("%s: sin swap", (servicio) => {
    const memoria = efectivo(base, servicio, "mem_limit");
    expect(memoria).toBeDefined();
    expect(efectivo(base, servicio, "memswap_limit")).toBe(memoria);
  });

  it("la carpeta de trabajos de la API es un tmpfs y no un volumen", () => {
    const entorno = efectivo(base, "api", "environment") ?? "";
    const carpeta = /NAVAJA_CARPETA_TRABAJOS:\s*(\S+)/.exec(entorno)?.[1];
    expect(carpeta).toBeDefined();
    const tmpfs = (efectivo(base, "api", "tmpfs") ?? "").split("\n");
    expect(tmpfs.some((m) => m.startsWith(`- ${carpeta}:`))).toBe(true);
    expect(efectivo(base, "api", "volumes")).toBeUndefined();
  });

  it("Caddy no guarda registros de acceso ni configuración", () => {
    // El único `log` es el global (nivel ERROR), dentro del primer bloque.
    const global = caddy.slice(0, caddy.indexOf("\n}") + 2);
    expect(caddy.match(/^\s*log\b/gm)).toHaveLength(1);
    expect(global).toMatch(/^\s*log\s*\{\s*level ERROR\s*\}/m);
    expect(global).toMatch(/^\s*admin off$/m);
    expect(global).toMatch(/^\s*persist_config off$/m);
  });
});

describe("puertos entre archivos", () => {
  const webDockerfile = etapaFinal("apps/web/Dockerfile");
  const entornoWeb = webDockerfile
    .filter((i) => i.nombre === "ENV")
    .map((i) => i.args)
    .join(" ");
  const cmdApi: string[] = JSON.parse(
    etapaFinal("apps/api/Dockerfile").find((i) => i.nombre === "CMD")?.args ??
      "[]",
  );

  it("web: escucha donde la buscan Caddy y su comprobación de salud", () => {
    const puerto = /\bPORT=(\d+)/.exec(entornoWeb)?.[1];
    // Sin HOSTNAME=0.0.0.0, Next escucha solo en el nombre del contenedor.
    expect(entornoWeb).toMatch(/\bHOSTNAME=0\.0\.0\.0\b/);
    expect(caddy).toMatch(new RegExp(`reverse_proxy web:${puerto}\\b`));
    expect(efectivo(base, "web", "healthcheck")).toContain(
      `http://127.0.0.1:${puerto}/`,
    );
  });

  it("api: escucha donde la buscan Caddy y su comprobación de salud", () => {
    const puerto = cmdApi[cmdApi.indexOf("--port") + 1];
    expect(cmdApi[cmdApi.indexOf("--host") + 1]).toBe("0.0.0.0");
    expect(caddy).toMatch(new RegExp(`reverse_proxy api:${puerto}\\b`));
    expect(efectivo(base, "api", "healthcheck")).toContain(
      `http://127.0.0.1:${puerto}/api/salud`,
    );
  });

  it("proxy: el puerto publicado y el de salud son los de Caddy", () => {
    const publicado = /:(\d+)"$/.exec(
      valor(local.servicios.get("proxy")?.get("ports")) ?? "",
    )?.[1];
    expect(caddy).toMatch(new RegExp(`^:${publicado} \\{`, "m"));
    const salud = /127\.0\.0\.1:(\d+)\//.exec(
      efectivo(base, "proxy", "healthcheck") ?? "",
    )?.[1];
    expect(caddy).toMatch(
      new RegExp(`^:${salud} \\{\\s*bind 127\\.0\\.0\\.1\\b`, "m"),
    );
  });
});

describe("imagen de la web", () => {
  it("la etapa final borra npm, npx, corepack y yarn", () => {
    const borrado = etapaFinal("apps/web/Dockerfile")
      .filter((i) => i.nombre === "RUN")
      .map((i) => i.args)
      .join(" ");
    for (const ruta of [
      "/usr/local/lib/node_modules",
      "/opt/yarn-*",
      "/usr/local/bin/npm",
      "/usr/local/bin/npx",
      "/usr/local/bin/corepack",
      "/usr/local/bin/yarn",
      "/usr/local/bin/yarnpkg",
    ]) {
      expect(borrado).toContain(ruta);
    }
  });

  it("el contexto deja fuera secretos y dependencias locales", () => {
    const reglas = lineasYaml(leer("apps/web/.dockerignore"));
    for (const regla of [".env", ".env.*", "node_modules/", ".next/"]) {
      expect(reglas).toContain(regla);
    }
  });

  it("el contexto deja fuera secretos también en subcarpetas", () => {
    const reglas = lineasYaml(leer("apps/web/.dockerignore"));
    for (const regla of ["**/.env", "**/.env.*", "**/*.pem", "**/*.key"]) {
      expect(reglas).toContain(regla);
    }
  });
});

describe("compose: límites del proceso", () => {
  it.each(SERVICIOS)("%s: sin volcados de memoria", (servicio) => {
    expect(efectivo(base, servicio, "ulimits")).toBe("core: 0");
  });

  it.each(SERVICIOS)("%s: con tope de procesos", (servicio) => {
    const tope = Number(efectivo(base, servicio, "pids_limit"));
    expect(tope).toBeGreaterThan(0);
    expect(tope).toBeLessThanOrEqual(1024);
  });
});

describe("compose: producción", () => {
  it("la etiqueta de las imágenes es obligatoria y no hay `latest`", () => {
    for (const servicio of ["web", "api"]) {
      const imagen = valor(produccion.servicios.get(servicio)?.get("image"));
      expect(
        imagen?.startsWith(
          `ghcr.io/solerito/navaja-${servicio}:\${NAVAJA_ETIQUETA:?`,
        ),
      ).toBe(true);
    }
    expect(leer("infra/compose.prod.yaml")).not.toMatch(/latest|:-/);
  });

  it("el ejemplo de entorno trae las dos variables obligatorias", () => {
    const ejemplo = leer("infra/.env.example");
    expect(ejemplo).toMatch(/^NAVAJA_ETIQUETA=\S+$/m);
    expect(ejemplo).toMatch(/^NAVAJA_RED_TUNEL=\S+$/m);
    expect(ejemplo).not.toMatch(/^NAVAJA_ETIQUETA=latest$/m);
  });
});

describe("Caddy: filtros antes de los servicios", () => {
  /** Lo que hay dentro de `route { ... }` hasta el primer `handle`. */
  const filtros = (() => {
    const inicio = caddy.indexOf("route {");
    const fin = caddy.indexOf("handle ", inicio);
    expect(inicio).toBeGreaterThan(-1);
    return caddy.slice(inicio, fin);
  })();

  it("responde 404 al optimizador de imágenes sin pasarlo a la web", () => {
    expect(filtros).toMatch(/^\s*@imagen path \/_next\/image\*$/m);
    expect(filtros).toMatch(/^\s*respond @imagen 404$/m);
  });

  it("corta las rutas largas con un 414 que pasa por handle_errors", () => {
    const patron = /^\s*@larga path_regexp (\S+)$/m.exec(filtros)?.[1];
    expect(patron).toBeDefined();
    expect(filtros).toMatch(/^\s*error @larga 414$/m);
    // RE2 (Go) no admite repeticiones de más de 1000.
    const repeticion = Number(/\{(\d+)\}/.exec(patron ?? "")?.[1]);
    expect(repeticion).toBeGreaterThan(0);
    expect(repeticion).toBeLessThanOrEqual(1000);
    // Mismo significado en JavaScript: `(?s)` es la bandera `s`.
    expect(patron?.startsWith("(?s)")).toBe(true);
    const regex = new RegExp((patron ?? "").replace("(?s)", ""), "s");
    const ruta = (n: number) => `/${"a".repeat(n - 1)}`;
    expect(regex.test(ruta(repeticion - 1))).toBe(false);
    expect(regex.test(ruta(repeticion))).toBe(true);
    // Un salto de línea (`%0A`) también cuenta.
    expect(regex.test(`/\n${"a".repeat(repeticion - 2)}`)).toBe(true);
  });

  it("limita el tamaño de la línea de petición y las cabeceras", () => {
    expect(caddy).toMatch(/^\s*max_header_size \d+KiB$/m);
  });
});

describe("Caddy: CSP parcial de la web", () => {
  const POLITICA =
    "img-src 'self' blob:; connect-src 'self'; media-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'";
  /** El bloque `handle { ... }` de la web: desde su `handle {` hasta `reverse_proxy web`. */
  const bloqueWeb = (() => {
    const proxy = caddy.indexOf("reverse_proxy web:");
    const inicio = caddy.lastIndexOf("handle {", proxy);
    expect(inicio).toBeGreaterThan(-1);
    return caddy.slice(inicio, proxy);
  })();
  const directivas = (texto: string) =>
    [...texto.matchAll(/Content-Security-Policy "([^"]*)"/g)].map((m) => m[1]);

  it("la web lleva la política, diferida para que valga también en su página de error", () => {
    expect(bloqueWeb).toMatch(
      /header \{\s*Content-Security-Policy "[^"]*"\s*defer\s*\}/,
    );
    expect(directivas(bloqueWeb)).toEqual([POLITICA]);
    // Una sola vez en todo el Caddyfile: la API responde JSON y no la necesita.
    expect(directivas(caddy)).toEqual([POLITICA]);
  });

  it("imágenes solo propias o blob: y sin lo que es de la tarea 18", () => {
    const partes = new Map(
      POLITICA.split(";").map((parte) => {
        const [nombre, ...valores] = parte.trim().split(/\s+/);
        return [nombre, valores] as const;
      }),
    );
    expect(partes.get("img-src")).toEqual(["'self'", "blob:"]);
    expect(partes.get("connect-src")).toEqual(["'self'"]);
    expect(partes.get("form-action")).toEqual(["'self'"]);
    for (const nombre of ["media-src", "object-src", "frame-src", "base-uri"]) {
      expect(partes.get(nombre)).toEqual(["'none'"]);
    }
    // Los scripts en línea de Next necesitan un nonce o un hash: tarea 18.
    for (const nombre of ["default-src", "script-src", "style-src"]) {
      expect(partes.has(nombre)).toBe(false);
    }
    expect(POLITICA).not.toContain("data:");
  });
});

describe("Caddy: página de error", () => {
  const fragmento = (() => {
    const inicio = caddy.indexOf("(pagina_error) {");
    expect(inicio).toBeGreaterThan(-1);
    return caddy.slice(inicio, caddy.indexOf("\n}", inicio));
  })();

  it("un solo fragmento con GET forzado, sin caché y con el estado recibido", () => {
    expect(fragmento).toMatch(/^\s*method GET$/m);
    expect(fragmento).toMatch(/^\s*header Cache-Control "no-store"$/m);
    expect(fragmento).toMatch(/^\s*rewrite \* \/error\.html$/m);
    expect(fragmento).toMatch(/file_server \{\s*status \{args\[0\]\}\s*\}/);
    // El fragmento se define antes de usarse.
    expect(caddy.indexOf("(pagina_error) {")).toBeLessThan(
      caddy.indexOf("import pagina_error"),
    );
  });

  it("lo usan los 5xx de la web y los errores del propio Caddy", () => {
    const respuesta = caddy.slice(caddy.indexOf("handle_response @fallo"));
    expect(respuesta).toMatch(
      /^handle_response @fallo \{\s*import pagina_error \{rp\.status_code\}\s*\}/,
    );
    const errores = caddy.slice(caddy.indexOf("handle_errors {"));
    expect(errores).toMatch(/import pagina_error \{err\.status_code\}/);
    expect(caddy.match(/import pagina_error/g)).toHaveLength(2);
  });
});

describe("comprobación de salud de web", () => {
  const ejecutar = promisify(execFile);
  const codigo = /"(fetch\('http:\/\/127\.0\.0\.1:3000\/'[^"]*)"/.exec(
    leer("infra/compose.yaml"),
  )?.[1];
  let servidor: Server | undefined;

  afterEach(async () => {
    await new Promise((fin) => (servidor ? servidor.close(fin) : fin(null)));
    servidor = undefined;
  });

  /** Arranca un servidor que responde con `estado` y devuelve su puerto. */
  async function escuchar(estado: number): Promise<number> {
    const s = createServer((_, res) => res.writeHead(estado).end("x"));
    servidor = s;
    await new Promise<void>((listo) => s.listen(0, "127.0.0.1", listo));
    return (s.address() as AddressInfo).port;
  }

  /** Ejecuta el comando de compose contra `puerto` y devuelve su código de salida. */
  async function salud(puerto: number): Promise<number> {
    if (!codigo) throw new Error("No se encuentra la comprobación de salud");
    const adaptado = codigo.replace("127.0.0.1:3000", `127.0.0.1:${puerto}`);
    try {
      await ejecutar(process.execPath, ["-e", adaptado], { timeout: 15_000 });
      return 0;
    } catch (error) {
      return (error as { code?: number }).code ?? -1;
    }
  }

  it("sale con 0 si la web responde 200", async () => {
    expect(await salud(await escuchar(200))).toBe(0);
  });

  it("sale con 1 si la web responde con error", async () => {
    expect(await salud(await escuchar(404))).toBe(1);
    await new Promise((fin) => servidor?.close(fin));
    expect(await salud(await escuchar(500))).toBe(1);
  });

  it("sale con 1 si no hay nadie escuchando", async () => {
    const puerto = await escuchar(200);
    await new Promise((fin) => servidor?.close(fin));
    servidor = undefined;
    expect(await salud(puerto)).toBe(1);
  });
});

/** Imágenes de las líneas FROM de un Dockerfile, sin las que son etapas previas. */
function imagenesFrom(ruta: string): string[] {
  const etapas = new Set<string>();
  const imagenes: string[] = [];
  for (const linea of leer(ruta).split("\n")) {
    const m = /^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?/i.exec(
      linea,
    );
    if (!m) continue;
    if (!etapas.has(m[1].toLowerCase())) imagenes.push(m[1]);
    if (m[2]) etapas.add(m[2].toLowerCase());
  }
  return imagenes;
}

/** `imagen:etiqueta@sha256:...`: la etiqueta para leerla y el digest para fijarla. */
const CON_DIGEST = /^[^\s@]+:[^\s@]+@sha256:[0-9a-f]{64}$/;

describe("imágenes base fijadas por digest", () => {
  it("todas las líneas FROM de la web llevan etiqueta y digest", () => {
    const imagenes = imagenesFrom("apps/web/Dockerfile");
    expect(imagenes.length).toBeGreaterThan(0);
    for (const imagen of imagenes) expect(imagen).toMatch(CON_DIGEST);
  });

  it("COPY --from y RUN --mount=...,from= de la web solo usan etapas anteriores", () => {
    // Una imagen ahí no pasaría por las líneas FROM: ni digest ni Dependabot.
    // Los indicadores pueden ir en cualquier orden (`COPY --link --from=`).
    const etapas = new Set<string>();
    const origenes: string[] = [];
    for (const { nombre, args } of instruccionesDockerfile(
      "apps/web/Dockerfile",
    )) {
      if (nombre === "FROM") {
        const etapa = /\sAS\s+(\S+)$/i.exec(args)?.[1];
        if (etapa) etapas.add(etapa.toLowerCase());
        continue;
      }
      const patron =
        nombre === "RUN" ? /--mount=\S*?\bfrom=([^,\s]+)/gi : /--from=(\S+)/gi;
      for (const [, origen] of args.matchAll(patron)) {
        origenes.push(origen);
        expect(etapas.has(origen.toLowerCase()), origen).toBe(true);
      }
    }
    expect(origenes.length).toBeGreaterThan(0);
  });

  it("la imagen de Caddy lleva etiqueta y digest", () => {
    expect(efectivo(base, "proxy", "image")).toMatch(CON_DIGEST);
  });

  it("Dependabot vigila las imágenes base, las acciones, npm y uv", () => {
    const texto = lineasYaml(leer(".github/dependabot.yml")).join("\n");
    expect(texto).toMatch(
      /package-ecosystem: docker\n\s*directories:\n\s*- \/apps\/web\n\s*- \/apps\/api\n/,
    );
    expect(texto).toMatch(
      /package-ecosystem: docker-compose\n\s*directory: \/infra\n/,
    );
    expect(texto).toMatch(
      /package-ecosystem: github-actions\n\s*directory: \/\n/,
    );
    expect(texto).toMatch(
      /package-ecosystem: npm\n\s*directory: \/apps\/web\n/,
    );
    expect(texto).toMatch(/package-ecosystem: uv\n\s*directory: \/apps\/api\n/);
  });

  it("Dependabot espera 7 días y no propone saltos de serie de Node ni de Python", () => {
    const texto = lineasYaml(leer(".github/dependabot.yml")).join("\n");
    const bloques = texto.split(/\n {2}- package-ecosystem: /).slice(1);
    expect(bloques).toHaveLength(5);
    for (const bloque of bloques) {
      expect(bloque).toMatch(/\n {4}cooldown:\n {6}default-days: 7(\n|$)/);
    }
    const docker = bloques.find((b) => b.startsWith("docker\n")) ?? "";
    expect(docker).toMatch(
      /\n {6}- dependency-name: node\n {8}update-types: \[version-update:semver-major\](\n|$)/,
    );
    expect(docker).toMatch(
      /\n {6}- dependency-name: python\n {8}update-types: \[version-update:semver-major, version-update:semver-minor\](\n|$)/,
    );
    // Los tipos de Node siguen a la serie de Node fijada en Dockerfile y CI.
    const npm = bloques.find((b) => b.startsWith("npm\n")) ?? "";
    expect(npm).toMatch(
      /\n {6}- dependency-name: "@types\/node"\n {8}update-types: \[version-update:semver-major\](\n|$)/,
    );
    // Menores y parches juntos; los mayores, cada uno en su pull request.
    const uv = bloques.find((b) => b.startsWith("uv\n")) ?? "";
    for (const bloque of [npm, uv]) {
      expect(bloque).toMatch(
        /\n {4}groups:\n {6}menores:\n {8}update-types: \[minor, patch\]\n/,
      );
    }
    // Ruff, la familia de PyMuPDF y onnxruntime, fuera del grupo de menores; la
    // familia de PyMuPDF, junta en el suyo (PyMuPDF4LLM exige su misma versión).
    expect(uv).toMatch(
      /\n {8}exclude-patterns: \[ruff, pymupdf, pymupdf4llm, pymupdf-layout, onnxruntime\]\n/,
    );
    expect(uv).toMatch(
      /\n {6}pymupdf:\n {8}patterns: \[pymupdf, pymupdf4llm, pymupdf-layout\]\n/,
    );
  });
});

describe("imagen de la web: Dockerfile", () => {
  const instrucciones = instruccionesDockerfile("apps/web/Dockerfile");

  it("sin directiva `# syntax=`, que descargaría un frontend sin fijar", () => {
    expect(leer("apps/web/Dockerfile")).not.toMatch(/^\s*#\s*syntax\s*=/im);
  });

  it("la etapa final lleva el origen y la licencia del repo", () => {
    const etiquetas = etapaFinal("apps/web/Dockerfile")
      .filter((i) => i.nombre === "LABEL")
      .map((i) => i.args)
      .join(" ");
    expect(instrucciones.length).toBeGreaterThan(0);
    expect(etiquetas).toContain(
      'org.opencontainers.image.source="https://github.com/Solerito/navaja"',
    );
    const licencia = /org\.opencontainers\.image\.licenses="([^"]+)"/.exec(
      etiquetas,
    )?.[1];
    expect(leer("LICENSE")).toMatch(
      /GNU AFFERO GENERAL PUBLIC LICENSE\s+Version 3,/,
    );
    // La misma en las imágenes, en `package.json` y en `pyproject.toml`.
    expect(licencia).toBe("AGPL-3.0-only");
    expect(JSON.parse(leer("apps/web/package.json")).license).toBe(
      "AGPL-3.0-only",
    );
    expect(leer("apps/api/pyproject.toml")).toMatch(
      /^license = "AGPL-3\.0-only"$/m,
    );
    // El mismo propietario que las imágenes de producción (GHCR, en minúsculas).
    const propietario = /^ghcr\.io\/([\w.-]+)\//.exec(
      valor(produccion.servicios.get("web")?.get("image")) ?? "",
    )?.[1];
    expect(etiquetas.toLowerCase()).toContain(
      `https://github.com/${propietario}/navaja"`,
    );
  });
});

const CI = leer(".github/workflows/ci.yml");
const ciRaiz = hijos(lineasYaml(CI), 0);
const lineasTrabajos = hijos(ciRaiz.get("jobs")?.slice(1) ?? [], 2);
const trabajos = new Map(
  [...lineasTrabajos].map(([nombre, lineas]) => [
    nombre,
    hijos(lineas.slice(1), 4),
  ]),
);

/** Pasos de un job: las líneas de cada elemento de `steps`. */
function pasos(trabajo: string): string[][] {
  const resultado: string[][] = [];
  let dentro = false;
  for (const linea of lineasTrabajos.get(trabajo)?.slice(1) ?? []) {
    const n = sangria(linea);
    if (n <= 4) {
      dentro = linea.trim() === "steps:";
    } else if (dentro && n === 6 && linea.trimStart().startsWith("- ")) {
      resultado.push([linea]);
    } else if (dentro && n > 6) {
      resultado.at(-1)?.push(linea);
    }
  }
  return resultado;
}

/** Valor de una clave dentro de un paso (`uses`, `node-version`...). */
function campo(paso: string[] | undefined, clave: string): string | undefined {
  const patron = new RegExp(`^\\s*(?:-\\s+)?${clave}:\\s*(.*)$`);
  for (const linea of paso ?? []) {
    const m = patron.exec(linea);
    if (m) return m[1].trim();
  }
  return undefined;
}

/** Las líneas de debajo de `with:` en un paso: las entradas de la acción. */
function entradas(paso: string[] | undefined): string[] {
  const resultado: string[] = [];
  let columna = -1;
  for (const linea of paso ?? []) {
    const m = /^(\s*)(-\s+)?with:$/.exec(linea);
    if (m) {
      columna = m[1].length + (m[2]?.length ?? 0);
    } else if (columna >= 0 && sangria(linea) > columna) {
      resultado.push(linea);
    } else {
      columna = -1;
    }
  }
  return resultado;
}

/** El `if` de un job que solo corre en pull requests. */
const SOLO_PULL_REQUEST = "github.event_name == 'pull_request'";

const usa = (paso: string[], accion: string) =>
  campo(paso, "uses")?.startsWith(`${accion}@`) ?? false;

/**
 * El texto de cada `run:` sin tocar, con todas las líneas de más sangría que
 * la clave: las de un bloque `|` y también las de un valor plano partido.
 * El `run:` de `defaults:` no es una orden (solo lleva `working-directory`).
 */
function bloquesRun(texto: string): string[] {
  const lineas = texto.split("\n");
  const bloques: string[] = [];
  lineas.forEach((linea, i) => {
    const m = /^(\s*)(-\s+)?run:\s*(.*)$/.exec(linea);
    if (!m) return;
    const columna = m[1].length + (m[2]?.length ?? 0);
    const padre = lineas
      .slice(0, i)
      .findLast(
        (l) =>
          l.trim() !== "" &&
          !l.trimStart().startsWith("#") &&
          sangria(l) < columna,
      );
    if (!m[2] && padre && /^\s*defaults:\s*(#.*)?$/.test(padre)) return;
    const bloque = [m[3]];
    for (const siguiente of lineas.slice(i + 1)) {
      if (siguiente.trim() !== "" && sangria(siguiente) <= columna) break;
      bloque.push(siguiente);
    }
    bloques.push(bloque.join("\n"));
  });
  return bloques;
}

/** Líneas sin comentarios ni vacías, saltando el contenido de los `run: |`. */
function lineasFueraDeRun(texto: string): string[] {
  const resultado: string[] = [];
  let columna = -1;
  for (const cruda of texto.split("\n")) {
    if (columna >= 0 && (cruda.trim() === "" || sangria(cruda) > columna)) {
      continue;
    }
    columna = -1;
    const linea = cruda.replace(/(^|\s)#.*$/, "").trimEnd();
    if (linea.trim() === "") continue;
    resultado.push(linea);
    const m = /^(\s*)(-\s+)?run:\s*[|>][-+]?$/.exec(linea);
    if (m) columna = m[1].length + (m[2]?.length ?? 0);
  }
  return resultado;
}

/**
 * Valor que el lector por sangría entiende: vacío, plano, entre comillas en
 * una línea y sin escapes, o una lista `[a, b]`. Fuera quedan los mapeos de
 * flujo, anclas, alias, etiquetas `!`, claves complejas `?` y bloques.
 */
const VALOR_SENCILLO =
  /^(?:|[^\s{}[\]&*!?|>"'%@`,#].*|"[^"\\]*"|'[^']*'|\[[^[\]{}"'\\]*\])$/;

/**
 * Lo que el lector por sangría de estas pruebas leería mal: líneas que no son
 * `clave: valor` con clave sin comillas, sangría que no es de dos en dos,
 * claves repetidas en un mismo mapeo y valores no sencillos. Con todo eso
 * fuera, `hijos`, `pasos` y `bloquesRun` ven lo mismo que GitHub.
 */
function yamlNoSencillo(texto: string): string[] {
  const problemas: string[] = [];
  const pila: { columna: number; claves: Set<string> }[] = [];
  for (const linea of lineasFueraDeRun(texto)) {
    const m = /^( *)(- )?([A-Za-z_][\w-]*):(?: +(.*))?$/.exec(linea);
    if (!m) {
      problemas.push(`no es «clave: valor»: ${linea}`);
      continue;
    }
    const [, espacios, guion = "", clave, contenido = ""] = m;
    const columna = espacios.length + guion.length;
    while ((pila.at(-1)?.columna ?? -1) > columna) pila.pop();
    if (guion && pila.at(-1)?.columna === columna) pila.pop();
    const padre = pila.at(-1);
    if (!padre || padre.columna < columna) {
      const esperada = padre ? padre.columna + (guion ? 4 : 2) : 0;
      if (columna !== esperada) problemas.push(`sangría inesperada: ${linea}`);
      pila.push({ columna, claves: new Set() });
    }
    const mapeo = pila[pila.length - 1];
    if (mapeo.claves.has(clave)) problemas.push(`clave repetida: ${linea}`);
    mapeo.claves.add(clave);
    const bloqueRun = clave === "run" && /^[|>][-+]?$/.test(contenido);
    if (!bloqueRun && !VALOR_SENCILLO.test(contenido)) {
      problemas.push(`valor no sencillo: ${linea}`);
    }
  }
  return problemas;
}

describe("CI: cadena de suministro", () => {
  it("no hay más workflows que ci.yml", () => {
    // Las demás pruebas solo leen ci.yml: otro archivo se saltaría todas.
    expect(readdirSync(join(RAIZ, ".github/workflows"))).toEqual(["ci.yml"]);
  });

  it("ci.yml usa solo el YAML sencillo que estas pruebas saben leer", () => {
    // Una clave entre comillas o con escapes (`"pull_request_target":`),
    // un mapeo de flujo (`- { run: ... }`) o un valor partido en varias
    // líneas pasarían por delante de las búsquedas por texto y por sangría.
    expect(yamlNoSencillo(CI)).toEqual([]);
  });

  it("solo acciones oficiales, fijadas por el SHA completo y con su versión", () => {
    const usos = [...CI.matchAll(/^\s*(?:-\s+)?uses:\s*(\S+)(.*)$/gm)];
    expect(usos.length).toBeGreaterThan(0);
    for (const [, accion, resto] of usos) {
      expect(accion).toMatch(
        /^(actions\/[\w.-]+|docker\/[\w.-]+|astral-sh\/setup-uv)@[0-9a-f]{40}$/,
      );
      expect(resto.trim()).toMatch(/^# v\d+\.\d+\.\d+$/);
    }
  });

  it("solo se dispara con pull requests y con push a main", () => {
    const eventos = hijos(ciRaiz.get("on")?.slice(1) ?? [], 2);
    expect([...eventos.keys()].sort()).toEqual(["pull_request", "push"]);
    expect(valor(eventos.get("push"))).toBe("branches: [main]");
    // Sin comentarios: la cabecera del archivo nombra lo que no se usa.
    expect(lineasYaml(CI).join("\n")).not.toMatch(
      /pull_request_target|workflow_run/,
    );
  });

  it("arriba solo lectura; escribir paquetes, solo en el job que publica", () => {
    expect(valor(ciRaiz.get("permissions"))).toBe("contents: read");
    const conPermisos = [...trabajos]
      .filter(([, claves]) => claves.has("permissions"))
      .map(([nombre]) => nombre);
    expect(conPermisos).toEqual(["publicar"]);
    expect(valor(trabajos.get("publicar")?.get("permissions"))).toBe(
      "contents: read\npackages: write",
    );
    expect(lineasYaml(CI).filter((l) => /:\s*write\b/.test(l))).toHaveLength(1);
  });

  it("el job que publica solo corre con un push a main y tras los demás", () => {
    const publicar = trabajos.get("publicar");
    expect(valor(publicar?.get("if"))).toBe(
      "github.event_name == 'push' && github.ref == 'refs/heads/main'",
    );
    const necesita = (valor(publicar?.get("needs")) ?? "")
      .replace(/^\[|\]$/g, "")
      .split(",")
      .map((n) => n.trim());
    for (const [nombre, claves] of trabajos) {
      if (nombre === "publicar") continue;
      // Un job que solo corre en pull requests no puede ser requisito: en
      // `main` se saltaría y GitHub saltaría también `publicar`.
      if (valor(claves.get("if")) === SOLO_PULL_REQUEST) {
        expect(necesita).not.toContain(nombre);
      } else {
        expect(claves.has("if")).toBe(false);
        expect(necesita).toContain(nombre);
      }
    }
  });

  it("contenedores solo corre en pull requests", () => {
    expect(valor(trabajos.get("contenedores")?.get("if"))).toBe(
      SOLO_PULL_REQUEST,
    );
  });

  it("publicar repite todo lo de contenedores antes de iniciar sesión y publicar", () => {
    const comprobacion = pasos("contenedores");
    const publicacion = pasos("publicar");
    expect(comprobacion.length).toBeGreaterThan(3);
    // Los mismos pasos, iguales y en el mismo orden (sin comentarios).
    expect(publicacion.slice(0, comprobacion.length)).toEqual(comprobacion);
    const ordenes = comprobacion.map((p) => bloquesRun(p.join("\n"))[0] ?? "");
    expect(ordenes).toContain(
      "docker compose up --build --wait --wait-timeout 180",
    );
    expect(ordenes).toContain(
      "bash ../.github/scripts/comprobar-contenedores.sh",
    );
    expect(valor(trabajos.get("publicar")?.get("defaults"))).toBe(
      valor(trabajos.get("contenedores")?.get("defaults")),
    );
    // Lo que viene después (etiqueta, inicio de sesión y publicación) solo
    // corre si todo lo anterior ha pasado: ningún `if` que lo fuerce.
    const despues = publicacion.slice(comprobacion.length);
    expect(despues.some((p) => usa(p, "docker/login-action"))).toBe(true);
    for (const paso of despues) expect(campo(paso, "if")).toBeUndefined();
  });

  it("ningún otro job inicia sesión en un registro ni ve el token", () => {
    // La única acción de Docker es la de iniciar sesión, solo en `publicar`.
    expect(
      [...CI.matchAll(/^\s*(?:-\s+)?uses:\s*(docker\/[\w.-]+)@/gm)].map(
        (m) => m[1],
      ),
    ).toEqual(["docker/login-action"]);
    for (const nombre of trabajos.keys()) {
      if (nombre === "publicar") continue;
      for (const paso of pasos(nombre)) {
        expect(usa(paso, "docker/login-action")).toBe(false);
      }
      // En todo el job, también en su `env:`, y con las dos formas del token.
      expect(lineasTrabajos.get(nombre)?.join("\n")).not.toMatch(
        /secrets\.|github\.token/,
      );
    }
  });

  it("nadie inicia sesión desde un `run:` ni desde el script", () => {
    const script = leer(".github/scripts/comprobar-contenedores.sh");
    for (const texto of [...bloquesRun(CI), script]) {
      expect(texto).not.toMatch(/\blogin\b|--password|\bbuildx\b/i);
    }
    expect(script).not.toMatch(/push/i);
  });

  it("checkout no guarda las credenciales en el repo", () => {
    const checkouts = [...trabajos.keys()]
      .flatMap((nombre) => pasos(nombre))
      .filter((paso) => usa(paso, "actions/checkout"));
    expect(checkouts).toHaveLength(trabajos.size);
    for (const paso of checkouts) {
      // Bajo `with:`: en `env:` del paso la acción no lo vería.
      expect(campo(entradas(paso), "persist-credentials")).toBe("false");
    }
  });

  it("sin expresiones de GitHub Actions dentro de `run:`", () => {
    const bloques = bloquesRun(CI);
    // Las órdenes de los cuatro jobs; el `run:` de `defaults:` no cuenta.
    expect(bloques.length).toBeGreaterThanOrEqual(18);
    expect(bloques.join("\n")).not.toContain("working-directory:");
    for (const bloque of bloques) expect(bloque).not.toContain("${{");
  });

  it("`defaults:` solo fija la carpeta de trabajo", () => {
    for (const claves of trabajos.values()) {
      const defecto = valor(claves.get("defaults"));
      if (defecto === undefined) continue;
      expect(defecto).toMatch(/^run:\nworking-directory: [\w./-]+$/);
    }
  });

  it("la web se construye sin telemetría de Next", () => {
    const entorno = (valor(trabajos.get("web")?.get("env")) ?? "").split("\n");
    expect(entorno).toContain('NEXT_TELEMETRY_DISABLED: "1"');
  });

  it("cada job tiene un tiempo máximo y los pull requests se cancelan", () => {
    expect(trabajos.size).toBeGreaterThan(0);
    for (const claves of trabajos.values()) {
      const minutos = Number(valor(claves.get("timeout-minutes")));
      expect(minutos).toBeGreaterThan(0);
      expect(minutos).toBeLessThanOrEqual(30);
    }
    const concurrencia = valor(ciRaiz.get("concurrency")) ?? "";
    expect(concurrencia).toContain("github.event.pull_request.number");
    expect(concurrencia).toContain("cancel-in-progress: true");
  });
});

describe("CI: versiones e imágenes", () => {
  const VERSION = /^\d+\.\d+\.\d+$/;

  it("Node: la misma versión exacta que el Dockerfile de la web", () => {
    const versiones = new Set(
      imagenesFrom("apps/web/Dockerfile").map(
        (imagen) => /^node:([^-@]+)-/.exec(imagen)?.[1],
      ),
    );
    expect(versiones.size).toBe(1);
    const [version] = versiones;
    expect(version).toMatch(VERSION);
    const paso = pasos("web").find((p) => usa(p, "actions/setup-node"));
    expect(campo(entradas(paso), "node-version")).toBe(version);
  });

  it("uv: la misma versión exacta que el Dockerfile de la API", () => {
    const version = imagenesFrom("apps/api/Dockerfile")
      .map((imagen) => /^ghcr\.io\/astral-sh\/uv:([^@]+)@/.exec(imagen)?.[1])
      .find(Boolean);
    expect(version).toMatch(VERSION);
    const paso = pasos("api").find((p) => usa(p, "astral-sh/setup-uv"));
    expect(campo(entradas(paso), "version")).toBe(version);
    // El sha256 del binario descargado: setup-uv lo comprueba.
    expect(campo(entradas(paso), "checksum")).toMatch(/^[0-9a-f]{64}$/);
  });

  it("Python: el mismo que la imagen de la API, sin que uv descargue otro", () => {
    const versiones = new Set(
      imagenesFrom("apps/api/Dockerfile")
        .map((imagen) => /^python:(\d+\.\d+\.\d+)-/.exec(imagen)?.[1])
        .filter(Boolean),
    );
    expect(versiones.size).toBe(1);
    const [version] = versiones;
    expect(version).toMatch(VERSION);
    const paso = pasos("api").find((p) => usa(p, "actions/setup-python"));
    expect(campo(entradas(paso), "python-version")).toBe(version);
    const entorno = (valor(trabajos.get("api")?.get("env")) ?? "").split("\n");
    expect(entorno).toContain(`UV_PYTHON: ${version}`);
    expect(entorno).toContain("UV_PYTHON_DOWNLOADS: never");
  });

  it("la API instala Ghostscript antes de las pruebas, que lo exigen en la CI", () => {
    const lista = pasos("api");
    const instalar = lista.findIndex((p) =>
      /apt-get install -y --no-install-recommends ghostscript$/.test(
        campo(p, "run") ?? "",
      ),
    );
    const pruebas = lista.findIndex((p) => campo(p, "run") === "uv run pytest");
    expect(instalar).toBeGreaterThan(-1);
    expect(pruebas).toBeGreaterThan(instalar);
    // Las pruebas que necesitan `gs` solo fallan (en vez de saltarse) con `CI`,
    // que GitHub define: nadie debe quitarla en el job.
    const entorno = valor(trabajos.get("api")?.get("env")) ?? "";
    expect(entorno).not.toMatch(/^CI:/m);
  });

  it("la etiqueta tiene el formato del ejemplo de NAVAJA_ETIQUETA", () => {
    const ejemplo =
      /^NAVAJA_ETIQUETA=(\S+)$/m.exec(leer("infra/.env.example"))?.[1] ?? "";
    const [, prefijoEjemplo, hexEjemplo] =
      /^(.*-)([0-9a-f]+)$/.exec(ejemplo) ?? [];
    expect(hexEjemplo).toBeDefined();
    const paso = pasos("publicar").find((p) => campo(p, "id") === "etiqueta");
    // La orden entera: sin sufijos ni una segunda línea que la sobrescriba.
    const calculo =
      /^echo "etiqueta=([\w-]*)\$\{GITHUB_SHA::(\d+)\}" >> "\$GITHUB_OUTPUT"$/.exec(
        bloquesRun(paso?.join("\n") ?? "")[0] ?? "",
      );
    expect(calculo?.[1]).toBe(prefijoEjemplo);
    expect(Number(calculo?.[2])).toBe(hexEjemplo?.length);
  });

  it("publica, con esa etiqueta, las imágenes comprobadas con los nombres de producción", () => {
    const produccionDe = (app: string) =>
      /^(\S+):\$\{NAVAJA_ETIQUETA:\?/.exec(
        valor(produccion.servicios.get(app)?.get("image")) ?? "",
      )?.[1];
    const localDe = (app: string) =>
      valor(local.servicios.get(app)?.get("image"));
    expect(produccionDe("web")).toBeDefined();
    expect(produccionDe("api")).toBeDefined();
    // En todo el archivo, sin comentarios quitados: solo estos dos `push`.
    const empujes = bloquesRun(CI)
      .flatMap((bloque) => bloque.split("\n"))
      .filter((linea) => /push/i.test(linea))
      .map((linea) => linea.trim());
    expect(empujes).toEqual([
      `docker push "${produccionDe("web")}:$ETIQUETA"`,
      `docker push "${produccionDe("api")}:$ETIQUETA"`,
    ]);
    // El paso que publica, entero: cada imagen es la local que se ha comprobado.
    const paso = pasos("publicar").find((p) =>
      (bloquesRun(p.join("\n"))[0] ?? "").includes("docker push"),
    );
    const orden = (bloquesRun(paso?.join("\n") ?? "")[0] ?? "")
      .split("\n")
      .map((linea) => linea.trim())
      .filter((linea) => linea !== "" && linea !== "|");
    expect(orden).toEqual([
      "set -euo pipefail",
      ...["web", "api"].flatMap((app) => [
        `docker tag ${localDe(app)} "${produccionDe(app)}:$ETIQUETA"`,
        `docker push "${produccionDe(app)}:$ETIQUETA"`,
      ]),
    ]);
    expect(campo(paso, "ETIQUETA")).toBe(
      `\${{ steps.etiqueta.outputs.etiqueta }}`,
    );
    expect(lineasYaml(CI).join("\n")).not.toMatch(/latest/);
  });
});

describe("CI: script de comprobación de los contenedores", () => {
  const script = leer(".github/scripts/comprobar-contenedores.sh");

  it("es bash y corta al primer fallo", () => {
    expect(script.startsWith("#!/usr/bin/env bash\n")).toBe(true);
    expect(script).toMatch(/^set -euo pipefail$/m);
  });

  it("comprueba lo que pide «Para cerrar la fase 0»", () => {
    for (const orden of [
      "caddy validate --config /etc/caddy/Caddyfile",
      'comprobar 200 "$base/"',
      'comprobar 200 "$base/api/salud"',
      "comprobar 414 ",
      'comprobar 404 "$base/_next/image',
      "docker compose stop web",
      'comprobar 502 "$base/"',
      'comprobar 502 --head "$base/"',
      "comprobar 502 --data ",
      "docker compose stop api",
      'comprobar 502 "$base/api/salud"',
    ]) {
      expect(script).toContain(orden);
    }
    // `--data` ya es un POST.
    expect(script).not.toMatch(/-X\s*POST/);
  });
  it("hace un trabajo de punta a punta con la herramienta de ejemplo", () => {
    for (const orden of [
      "comprobar 202 --data-binary ",
      "-H 'Content-Type: application/pdf'",
      '"$base/api/trabajos?herramienta=ejemplo-servidor"',
      'comprobar 200 "$base/api/trabajos/$id"',
      'contiene \'"estado":"terminado"\'',
      'comprobar 200 "$base/api/trabajos/$id/resultado"',
      'cmp -s "$cuerpo" "$pdf"',
      "^x-content-type-options: nosniff",
      'comprobar 404 "$base/api/trabajos/$id/resultado"',
    ]) {
      expect(script).toContain(orden);
    }
    // El trabajo va antes de parar la API.
    expect(script.indexOf("herramienta=ejemplo-servidor")).toBeLessThan(
      script.indexOf("docker compose stop api"),
    );
  });

  it("comprime de punta a punta con Ghostscript dentro del contenedor", () => {
    for (const orden of [
      '"$base/api/trabajos?herramienta=comprimir"',
      'comprobar 200 "$base/api/trabajos/$id_comprimir"',
      `contiene '"aviso":"original-devuelto"'`,
      'comprobar 200 "$base/api/trabajos/$id_comprimir/resultado"',
      'cmp -s "$cuerpo" "$pdf_comprimir"',
      "grep -qF 'herramienta=comprimir' \"$registros\"",
      'for secreto in "$id_comprimir" "$(basename "$pdf_comprimir")"; do',
    ]) {
      expect(script).toContain(orden);
    }
    // Antes de parar la API.
    expect(script.indexOf("herramienta=comprimir")).toBeLessThan(
      script.indexOf("docker compose stop api"),
    );
  });

  it("convierte a Markdown de punta a punta dentro del contenedor", () => {
    for (const orden of [
      '"$base/api/trabajos?herramienta=pdf-a-markdown"',
      'comprobar 200 "$base/api/trabajos/$id_markdown"',
      'comprobar 200 "$base/api/trabajos/$id_markdown/resultado"',
      'filename="documento.zip"',
      "^content-type: application/zip",
      "grep -qF 'herramienta=pdf-a-markdown' \"$registros\"",
      'for secreto in "$id_markdown" "$(basename "$pdf_markdown")" \'marca-pdf-a-markdown\' \\',
      // Ni la carpeta al azar del resultado ni la opción elegida.
      "  \"$carpeta_markdown\" 'obsidian'; do",
      // Con enlaces de Obsidian; la carpeta sale de leer el `.zip`.
      'X-Navaja-Opciones: {"enlaces":"obsidian","imagenes":"incluir"}',
      "carpeta_markdown=$(",
    ]) {
      expect(script).toContain(orden);
    }
    // Antes de leer los registros y de parar la API.
    expect(script.indexOf("herramienta=pdf-a-markdown")).toBeLessThan(
      script.indexOf("docker compose logs --no-color api proxy"),
    );
  });

  it("comprueba que la web llega con la CSP del proxy", () => {
    expect(script).toContain(
      `grep -qiF "content-security-policy: img-src 'self' blob:; connect-src 'self';" "$cabeceras"`,
    );
  });

  it("imprime la versión de Ghostscript de la imagen, con la API en marcha", () => {
    const orden = "docker compose exec -T api gs --version";
    expect(script).toContain(orden);
    expect(script.indexOf(orden)).toBeLessThan(
      script.indexOf("docker compose stop api"),
    );
  });

  it("tras el trabajo, los registros no llevan el id, el nombre ni el contenido", () => {
    const registros = script.indexOf(
      "docker compose logs --no-color api proxy",
    );
    expect(registros).toBeGreaterThan(-1);
    // Después de la descarga y con los dos servicios aún en marcha.
    expect(registros).toBeGreaterThan(
      script.indexOf('comprobar 404 "$base/api/trabajos/$id/resultado"'),
    );
    expect(registros).toBeLessThan(script.indexOf("docker compose stop web"));
    for (const orden of [
      "grep -qF 'herramienta=ejemplo-servidor' \"$registros\"",
      'for secreto in "$id" "$(basename "$pdf")" \'comprobacion-de-navaja\'; do',
      'if grep -qF -- "$secreto" "$registros"; then',
    ]) {
      expect(script).toContain(orden);
    }
  });
});

describe("compose: herramienta de ejemplo", () => {
  const variable = "NAVAJA_HERRAMIENTA_EJEMPLO";

  it("solo se publica en local (y en la CI), nunca en producción", () => {
    expect(efectivo(local, "api", "environment")).toContain(`${variable}: "1"`);
    for (const ruta of ["infra/compose.yaml", "infra/compose.prod.yaml"]) {
      expect(leer(ruta)).not.toContain(variable);
    }
  });
});

describe("compose: aislamiento de los trabajos", () => {
  const variable = "NAVAJA_PERMITIR_SIN_LANDLOCK";

  it("ningún compose permite arrancar la API sin Landlock", () => {
    for (const ruta of [
      "infra/compose.yaml",
      "infra/compose.override.yaml",
      "infra/compose.prod.yaml",
    ]) {
      expect(leer(ruta)).not.toContain(variable);
    }
    expect(efectivo(local, "api", "environment") ?? "").not.toContain(variable);
  });

  it("la CI no arranca la API sin Landlock", () => {
    expect(CI).not.toContain(variable);
  });

  it("el servicio api no lee variables de un archivo (env_file)", () => {
    // Con `env_file`, la variable podría colarse desde un `.env` que estas pruebas no ven.
    for (const [nombre, archivo] of Object.entries(ARCHIVOS)) {
      expect(efectivo(archivo, "api", "env_file"), nombre).toBeUndefined();
    }
  });
});
