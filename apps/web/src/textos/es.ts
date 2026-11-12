import type { CodigoError, Donde } from "@/herramientas/tipos";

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
  privacidad: {
    etiquetas: {
      navegador: "Se procesa en tu navegador. El archivo no sale de tu equipo.",
      servidor:
        "Se procesa en nuestro servidor. El archivo y el resultado se borran al descargarlo o, como mucho, a los 15 minutos.",
      "servidor-ia": "Se envía a un servicio externo de IA.",
    } satisfies Record<Donde, string>,
  },
  /** Nombre y descripción de cada herramienta, por su id. */
  herramientas: {
    "ejemplo-navegador": {
      nombre: "Ejemplo en el navegador",
      descripcion:
        "Devuelve el mismo PDF que recibe. Sirve para probar el flujo.",
    },
  },
  errores: {
    "sin-archivos":
      "Faltan archivos: elige los PDF que necesita esta herramienta.",
    "demasiados-archivos":
      "Has elegido más archivos de los que admite esta herramienta.",
    "no-es-pdf": "Uno de los archivos no es un PDF.",
    "demasiado-grande":
      "Uno de los archivos supera el tamaño máximo permitido.",
    cancelado: "Se ha cancelado el proceso.",
    desconocido: "Algo ha fallado al procesar el archivo. Vuelve a intentarlo.",
  } satisfies Record<CodigoError, string>,
} as const;
