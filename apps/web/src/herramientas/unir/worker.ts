/**
 * Worker de la unión: así pdf-lib no bloquea la interfaz mientras trabaja.
 * Cada unión crea su worker y lo termina al acabar, y con él su memoria.
 */
import { atenderPeticion, type PeticionUnion } from "./protocolo";

self.addEventListener("message", (evento: MessageEvent<PeticionUnion>) => {
  void atenderPeticion(evento.data, (respuesta, transferir = []) => {
    self.postMessage(respuesta, { transfer: transferir });
  });
});
