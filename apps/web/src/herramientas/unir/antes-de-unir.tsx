import { textos } from "@/textos/es";

/**
 * Unir no tiene opciones que elegir: aquí solo se dice, antes de pulsar
 * «Procesar», lo que el resultado cambia (las firmas digitales dejan de valer),
 * como hace `comprimir` debajo de su selector.
 */
export function AntesDeUnir() {
  return (
    <p className="text-acero text-sm">{textos.opciones.unir.antesDeUnir}</p>
  );
}
