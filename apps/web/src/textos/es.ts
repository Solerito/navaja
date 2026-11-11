/**
 * Todos los textos visibles de la interfaz, en español.
 * Ningún componente escribe texto directamente: lo toma de aquí.
 */
export const textos = {
  sitio: {
    nombre: "Navaja",
    descripcion: "Caja de herramientas de PDF, en español y sin cuentas.",
  },
  noEncontrada: {
    titulo: "Página no encontrada",
    descripcion: "La dirección no existe o ha cambiado.",
    volver: "Volver al inicio",
  },
  errorGlobal: {
    titulo: "Algo ha fallado",
    descripcion: "Ha ocurrido un error inesperado.",
    reintentar: "Volver a intentarlo",
  },
} as const;
