import type {
  Contexto,
  HerramientaNavegador,
  IdHerramienta,
  Resultado,
} from "../contrato";

/**
 * Herramienta solo para las pruebas del flujo: no está en el registro ni en
 * la web. Admite un PDF y devuelve el mismo. El id es falso a propósito (no
 * tiene textos en `es.ts`): el flujo no los usa.
 */
export const herramientaDePrueba: HerramientaNavegador<Record<string, never>> =
  {
    ficha: {
      id: "de-prueba" as IdHerramienta,
      donde: "navegador",
      entrada: { minimoArchivos: 1, maximoArchivos: 1 },
      limites: { tamanoMaximoBytes: 50 * 1024 * 1024, paginasMaximas: 300 },
    },
    opcionesPorDefecto: {},
    async ejecutar(
      archivos: readonly File[],
      _opciones: Record<string, never>,
      contexto: Contexto,
    ): Promise<Resultado> {
      const [archivo] = archivos;
      if (archivo === undefined) {
        throw new Error("Falta el archivo de entrada.");
      }
      const base = archivo.name.replace(/\.pdf$/i, "");
      contexto.avisarProgreso?.(1);
      return {
        nombre: base === "" ? "copia.pdf" : `${base}-copia.pdf`,
        datos: archivo.slice(0, archivo.size, "application/pdf"),
      };
    },
  };
