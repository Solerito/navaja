import { beforeAll, describe, expect, it } from "vitest";
import {
  type CodigoError,
  ErrorHerramienta,
  ejecutarHerramienta,
  esDeNavegador,
  type Ficha,
  type HerramientaNavegador,
  type IdHerramienta,
  type Resultado,
  validarEntrada,
} from "./contrato";
import { crearPdfDePrueba } from "./pruebas/pdf-de-prueba";
import { herramientas } from "./registro";

beforeAll(async () => {
  // La primera carga del motor de unir (pdf-lib) tarda: que no cuente en la
  // primera prueba que une, que con todos los archivos en paralelo pasaba de 5 s.
  await import("./unir/protocolo");
}, 120_000);

const LIMITE = 1024;

const fichaFalsa: Ficha<"navegador"> = {
  // Id falso a propósito: esta herramienta no se registra ni tiene textos.
  id: "falsa" as IdHerramienta,
  donde: "navegador",
  entrada: { minimoArchivos: 1, maximoArchivos: 2 },
  limites: { tamanoMaximoBytes: LIMITE, paginasMaximas: 1 },
};

/** Herramienta falsa que cuenta sus ejecuciones y hace lo que se le pida. */
function herramientaFalsa(
  ejecutar: HerramientaNavegador<null>["ejecutar"] = (archivos) =>
    Promise.resolve({
      nombre: "salida.pdf",
      datos: archivos[0] ?? new Blob(),
    }),
): HerramientaNavegador<null> & { ejecuciones: number } {
  const herramienta = {
    ficha: fichaFalsa,
    opcionesPorDefecto: null,
    ejecuciones: 0,
    ejecutar: (
      ...argumentos: Parameters<HerramientaNavegador<null>["ejecutar"]>
    ): Promise<Resultado> => {
      herramienta.ejecuciones += 1;
      return ejecutar(...argumentos);
    },
  };
  return herramienta;
}

function archivo(
  bytes: Uint8Array<ArrayBuffer> | string,
  nombre = "archivo.pdf",
): File {
  return new File([bytes], nombre, { type: "application/pdf" });
}

async function esperarError(
  promesa: Promise<unknown>,
  codigo: CodigoError,
): Promise<ErrorHerramienta> {
  const error = await promesa.then(
    () => undefined,
    (motivo: unknown) => motivo,
  );
  expect(error).toBeInstanceOf(ErrorHerramienta);
  expect((error as ErrorHerramienta).codigo).toBe(codigo);
  return error as ErrorHerramienta;
}

describe("validación de la cabecera", () => {
  it.each([
    ["vacío (0 bytes)", new Uint8Array()],
    ["solo %PDF (4 bytes)", "%PDF"],
    ["con un espacio delante", " %PDF-1.4\n%%EOF\n"],
    ["con BOM delante", "﻿%PDF-1.4\n%%EOF\n"],
    ["en minúsculas", "%pdf-1.4\n%%EOF\n"],
  ])("un archivo %s falla con no-es-pdf", async (_caso, contenido) => {
    const herramienta = herramientaFalsa();
    await esperarError(
      ejecutarHerramienta(herramienta, [archivo(contenido)], null),
      "no-es-pdf",
    );
    expect(herramienta.ejecuciones).toBe(0);
  });

  it("exactamente %PDF- (5 bytes) pasa la validación de cabecera", async () => {
    await expect(
      validarEntrada(fichaFalsa, [archivo("%PDF-")]),
    ).resolves.toBeUndefined();
  });

  it("no se fía de la extensión ni del tipo MIME", async () => {
    const sinExtension = new File(
      [await crearPdfDePrueba().arrayBuffer()],
      "informe",
      { type: "" },
    );
    await expect(
      validarEntrada(fichaFalsa, [sinExtension]),
    ).resolves.toBeUndefined();
  });

  it("si un archivo de varios no es PDF, falla aunque el otro lo sea", async () => {
    await esperarError(
      ejecutarHerramienta(
        herramientaFalsa(),
        [crearPdfDePrueba(), archivo("MZ\u0090\u0000")],
        null,
      ),
      "no-es-pdf",
    );
  });
});

describe("límite de tamaño", () => {
  it("un PDF justo en el límite se procesa", async () => {
    const herramienta = herramientaFalsa();
    const pdf = crearPdfDePrueba({ tamano: LIMITE });
    expect(pdf.size).toBe(LIMITE);
    await expect(
      ejecutarHerramienta(herramienta, [pdf], null),
    ).resolves.toBeDefined();
    expect(herramienta.ejecuciones).toBe(1);
  });

  it("un byte por encima falla con demasiado-grande sin ejecutar", async () => {
    const herramienta = herramientaFalsa();
    await esperarError(
      ejecutarHerramienta(
        herramienta,
        [crearPdfDePrueba({ tamano: LIMITE + 1 })],
        null,
      ),
      "demasiado-grande",
    );
    expect(herramienta.ejecuciones).toBe(0);
  });

  it("el segundo archivo también cuenta para el límite", async () => {
    await esperarError(
      ejecutarHerramienta(
        herramientaFalsa(),
        [crearPdfDePrueba(), crearPdfDePrueba({ tamano: LIMITE + 1 })],
        null,
      ),
      "demasiado-grande",
    );
  });
});

describe("nombres de archivo raros", () => {
  it.each([
    "mi informe.v2.final.pdf",
    "Año fiscal – cuentas ñ é.pdf",
    "informe",
    ".pdf",
    "   .pdf",
  ])("acepta «%s» si el contenido es PDF", async (nombre) => {
    await expect(
      ejecutarHerramienta(
        herramientaFalsa(),
        [crearPdfDePrueba({ nombre })],
        null,
      ),
    ).resolves.toBeDefined();
  });

  it("dos veces el mismo archivo cuenta como dos archivos", async () => {
    const pdf = crearPdfDePrueba();
    const herramienta = herramientaFalsa();
    await expect(
      ejecutarHerramienta(herramienta, [pdf, pdf], null),
    ).resolves.toBeDefined();
    await esperarError(
      ejecutarHerramienta(herramienta, [pdf, pdf, pdf], null),
      "demasiados-archivos",
    );
  });
});

describe("errores de la herramienta", () => {
  it.each([
    ["una cadena", "fallo en secreto.pdf"],
    ["undefined", undefined],
    ["un objeto cualquiera", { nombre: "secreto.pdf" }],
  ])("si rechaza con %s, se envuelve en desconocido", async (_caso, motivo) => {
    const herramienta = herramientaFalsa(() => Promise.reject(motivo));
    const error = await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba()], null),
      "desconocido",
    );
    expect(error.message).not.toContain("secreto.pdf");
    expect(error.cause).toBe(motivo);
  });

  it("si lanza de forma síncrona, se envuelve en desconocido", async () => {
    const herramienta = herramientaFalsa(() => {
      throw "lanzado sin promesa";
    });
    await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba()], null),
      "desconocido",
    );
  });

  it("el mensaje de desconocido no incluye el nombre del archivo", async () => {
    const nombre = "nombre-muy-concreto-ñ.pdf";
    const herramienta = herramientaFalsa((archivos) =>
      Promise.reject(new Error(`No se pudo leer ${archivos[0]?.name}`)),
    );
    const error = await esperarError(
      ejecutarHerramienta(herramienta, [crearPdfDePrueba({ nombre })], null),
      "desconocido",
    );
    expect(error.message).not.toContain(nombre);
  });
});

describe("cancelación", () => {
  it("con la señal ya abortada no ejecuta la herramienta y rechaza", async () => {
    const herramienta = herramientaFalsa();
    const controlador = new AbortController();
    controlador.abort();
    const resultado = await ejecutarHerramienta(
      herramienta,
      [crearPdfDePrueba()],
      null,
      { senal: controlador.signal },
    ).then(
      () => "resuelta",
      () => "rechazada",
    );
    expect(resultado).toBe("rechazada");
    expect(herramienta.ejecuciones).toBe(0);
  });
});

describe.each(
  herramientas
    .filter(esDeNavegador)
    .map((herramienta) => [herramienta.ficha.id, herramienta] as const),
)("contrato de navegador, bordes: %s", (_id, herramienta) => {
  const { ficha, opcionesPorDefecto } = herramienta;
  const relleno = (cantidad: number): File[] =>
    Array.from({ length: Math.max(cantidad, 0) }, (_, i) =>
      crearPdfDePrueba({ nombre: `relleno-${i}.pdf` }),
    );

  it("un archivo vacío falla con no-es-pdf", async () => {
    await esperarError(
      ejecutarHerramienta(
        herramienta,
        [
          archivo(new Uint8Array()),
          ...relleno(ficha.entrada.minimoArchivos - 1),
        ],
        opcionesPorDefecto,
      ),
      "no-es-pdf",
    );
  });

  it("un PDF justo en el límite pasa la validación", async () => {
    const pdf = crearPdfDePrueba({ tamano: ficha.limites.tamanoMaximoBytes });
    expect(pdf.size).toBe(ficha.limites.tamanoMaximoBytes);
    await expect(
      validarEntrada(ficha, [
        pdf,
        ...relleno(ficha.entrada.minimoArchivos - 1),
      ]),
    ).resolves.toBeUndefined();
  });

  it("con nombres con tildes, espacios y varios puntos devuelve un resultado", async () => {
    const archivos = [
      crearPdfDePrueba({ nombre: "mi informe ñ.v2.final.pdf" }),
      ...relleno(ficha.entrada.minimoArchivos - 1),
    ];
    const resultado = await ejecutarHerramienta(
      herramienta,
      archivos,
      opcionesPorDefecto,
    );
    expect(resultado.nombre).not.toBe("");
    expect(resultado.datos.size).toBeGreaterThan(0);
  });
});
