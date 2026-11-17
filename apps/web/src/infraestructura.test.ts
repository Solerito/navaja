import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { promisify } from "node:util";
import { afterEach, describe, expect, it } from "vitest";

/**
 * Propiedades de `infra/` y de la imagen de la web que no se ven sin Docker:
 * qué se publica, el endurecimiento de los contenedores, que nada se guarda en
 * disco ni en registros de acceso y que los puertos encajan entre archivos.
 * Los YAML se leen con búsquedas por sangría, sin librería: bastan para estos
 * archivos (sangría de dos espacios, sin bloques de texto multilínea).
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

/** Instrucciones de la última etapa de un Dockerfile, sin comentarios. */
function etapaFinal(ruta: string): { nombre: string; args: string }[] {
  const unidas = leer(ruta)
    .split("\n")
    .filter((l) => !l.trimStart().startsWith("#"))
    .join("\n")
    .replace(/\\\n/g, " ");
  const instrucciones = unidas
    .split("\n")
    .filter((l) => l.trim())
    .map((l) => {
      const [nombre, ...resto] = l.trim().split(/\s+/);
      return { nombre: nombre.toUpperCase(), args: resto.join(" ") };
    });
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
