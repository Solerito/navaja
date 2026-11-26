import type { CodigoError, Donde } from "@/herramientas/tipos";

/**
 * Todos los textos visibles de la interfaz, en español.
 * Ningún componente escribe texto directamente: lo toma de aquí.
 */
export const textos = {
  sitio: {
    nombre: "Navaja",
    descripcion: "Caja de herramientas de PDF, en español y sin cuentas.",
    /** Título de cada pestaña; `%s` es el título de la página. */
    plantillaTitulo: "%s · Navaja",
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
  inicio: {
    tituloHerramientas: "Herramientas",
  },
  herramienta: {
    volver: "Todas las herramientas",
    noDisponible:
      "Esta herramienta todavía no está disponible: se procesará en el servidor y esa parte aún no está lista.",
  },
  subida: {
    elegir: (varios: boolean) => (varios ? "Elige tus PDF" : "Elige un PDF"),
    arrastrar: (varios: boolean) =>
      varios ? "o arrástralos aquí" : "o arrástralo aquí",
    limites: (minimo: number, maximo: number, tamano: string) => {
      if (maximo === 1) {
        return `Un PDF de hasta ${tamano}.`;
      }
      if (minimo === maximo) {
        return `${maximo} PDF de hasta ${tamano} cada uno.`;
      }
      return `De ${minimo} a ${maximo} PDF, de hasta ${tamano} cada uno.`;
    },
    tituloLista: "Archivos elegidos",
    /** La posición distingue dos archivos con el mismo nombre; con uno solo sobra. */
    quitar: (nombre: string, posicion: number, total: number) =>
      total > 1
        ? `Quitar ${nombre} (${posicion} de ${total})`
        : `Quitar ${nombre}`,
    quitarCorto: "Quitar",
    anadidos: (cantidad: number) =>
      cantidad === 1
        ? "Se ha añadido 1 archivo."
        : `Se han añadido ${cantidad} archivos.`,
    quitado: (nombre: string) => `Se ha quitado ${nombre}.`,
    tituloRechazos: "Algunos archivos no se han añadido",
    rechazos: {
      noEsPdf: (nombre: string) => `«${nombre}» no es un PDF.`,
      demasiadoGrande: (nombre: string, maximo: string) =>
        `«${nombre}» pesa más de ${maximo}, el máximo por archivo.`,
      ilegible: (nombre: string) => `No se ha podido leer «${nombre}».`,
      demasiados: (maximo: number) =>
        maximo === 1
          ? "Esta herramienta admite un solo archivo; se ha quedado el primero."
          : `Esta herramienta admite como mucho ${maximo} archivos; el resto no se ha añadido.`,
    },
  },
  flujo: {
    procesar: "Procesar",
    procesando: "Procesando…",
    progreso: "Progreso",
    tituloResultado: "Listo",
    resultadoListo: "Tu archivo está listo para descargar.",
    descargar: "Descargar",
    empezarDeNuevo: "Empezar de nuevo",
    tituloError: "No se ha podido procesar",
  },
  /** Unidades de tamaño; reciben la cifra ya formateada en español. */
  tamanos: {
    bytes: (cifra: string) => `${cifra}\u00a0B`,
    kb: (cifra: string) => `${cifra}\u00a0KB`,
    mb: (cifra: string) => `${cifra}\u00a0MB`,
    gb: (cifra: string) => `${cifra}\u00a0GB`,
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
    "opciones-no-validas":
      "Las opciones elegidas no son válidas para esta herramienta.",
    cancelado: "Se ha cancelado el proceso.",
    desconocido: "Algo ha fallado al procesar el archivo. Vuelve a intentarlo.",
    "tiempo-agotado":
      "El archivo ha tardado demasiado en procesarse y se ha detenido. Prueba con uno más pequeño.",
    "subida-lenta":
      "La subida ha tardado demasiado. Comprueba tu conexión y vuelve a intentarlo.",
    "cola-llena":
      "El servidor está ocupado ahora mismo. Vuelve a intentarlo en unos minutos.",
    "trabajo-no-encontrado":
      "El resultado ya no está disponible. Vuelve a subir el archivo.",
  } satisfies Record<CodigoError, string>,
} as const;
