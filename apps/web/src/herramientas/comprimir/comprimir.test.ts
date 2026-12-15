import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { textos } from "@/textos/es";
import { esDeNavegador } from "../contrato";
import { obtenerHerramienta } from "../registro";
import { comprimir } from ".";
import { NIVELES } from "./opciones";

/** La herramienta y los avisos deben decir lo mismo en la web y en el servidor. */
const API = join(import.meta.dirname, "../../../../api/src/navaja_api");
const leer = (ruta: string) => readFileSync(join(API, ruta), "utf8");

/** Los literales de `Nombre = Literal[...]` en un archivo de Python. */
function literales(codigo: string, nombre: string): string[] {
  const cuerpo = new RegExp(`^${nombre} = Literal\\[([^\\]]*)\\]`, "m").exec(
    codigo,
  )?.[1];
  if (cuerpo === undefined) {
    throw new Error(`No se encuentra ${nombre}`);
  }
  return [...cuerpo.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
}

describe("comprimir en la web", () => {
  it("está en el registro y se ejecuta en el servidor", () => {
    expect(obtenerHerramienta("comprimir")).toBe(comprimir);
    expect(esDeNavegador(comprimir)).toBe(false);
    expect(comprimir.ficha.donde).toBe("servidor");
  });

  it("los niveles y el de por defecto son los del servidor", () => {
    const codigo = leer("herramientas/comprimir/herramienta.py");
    expect([...NIVELES]).toEqual(literales(codigo, "Nivel"));
    expect(codigo).toContain(
      `nivel: Nivel = "${comprimir.opcionesPorDefecto.nivel}"`,
    );
  });

  it("los límites son los de la ficha del servidor", () => {
    const codigo = leer("herramientas/comprimir/herramienta.py");
    const { tamanoMaximoBytes, paginasMaximas } = comprimir.ficha.limites;
    expect(tamanoMaximoBytes).toBe(50 * 1024 * 1024);
    expect(codigo).toContain("tamano_maximo_bytes=50 * 1024 * 1024");
    expect(codigo).toContain(`paginas_maximas=${paginasMaximas}`);
  });

  it("cada nivel tiene nombre y descripción en es.ts", () => {
    for (const nivel of NIVELES) {
      const { nombre, descripcion } = textos.opciones.comprimir.niveles[nivel];
      expect(nombre).toBeTruthy();
      expect(descripcion).toBeTruthy();
    }
  });
});

describe("avisos del resultado", () => {
  it("la web conoce los mismos avisos que el servidor y tiene un texto para cada uno", () => {
    const servidor = literales(leer("herramientas/tipos.py"), "Aviso");
    expect(Object.keys(textos.avisos).sort()).toEqual([...servidor].sort());
  });
});
