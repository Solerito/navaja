import { textos } from "@/textos/es";
import { ficha } from "./ficha";

/**
 * Sin opciones todavía: aquí solo se dice, antes de pulsar «Procesar», qué PDF
 * no admite el servidor y qué se descarga (un `.md`, o un `.zip` si hay
 * imágenes). Que se procesa en el servidor ya lo dice la etiqueta de
 * privacidad de la página.
 */
export function AntesDeConvertir() {
  return (
    <p className="text-acero text-sm">
      {textos.opciones["pdf-a-markdown"].antesDeSubir(
        ficha.limites.paginasMaximas,
      )}
    </p>
  );
}
