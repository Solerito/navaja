import { textos } from "@/textos/es";

/**
 * Unir no tiene opciones que elegir: aquí solo se dice, antes de pulsar
 * «Procesar», qué PDF no admite (los protegidos, también solo con
 * restricciones) y lo que el resultado cambia (las firmas digitales dejan de
 * valer), como hace `comprimir` debajo de su selector.
 */
export function AntesDeUnir() {
  return (
    <p className="text-acero text-sm">{textos.opciones.unir.antesDeUnir}</p>
  );
}
