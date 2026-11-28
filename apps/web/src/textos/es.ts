import type {
  Aviso,
  CodigoError,
  Donde,
  EtapaServidor,
} from "@/herramientas/tipos";

/** Lo que hay que hacer con cada error. */
const consejos = {
  protegido:
    "Ábrelo con la contraseña, guarda una copia sin ella (por ejemplo, con «Imprimir» y «Guardar como PDF») y vuelve a intentarlo con esa copia.",
  danado:
    "Prueba a abrirlo y guardarlo de nuevo como PDF, o vuelve a empezar sin él.",
} as const;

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
    /** En qué punto va un trabajo del servidor; se lee bajo «Procesando…». */
    etapas: {
      subiendo: "Subiendo el archivo al servidor…",
      "en-cola": "En cola, esperando turno…",
      procesando: "El servidor está procesando tu archivo…",
      descargando: "Descargando el resultado…",
    } satisfies Record<EtapaServidor, string>,
  },
  /** Lo que se explica junto a un resultado correcto, por su código. */
  avisos: {
    "original-devuelto":
      "No hemos conseguido un archivo más ligero con todas sus páginas, así que te devolvemos el original sin cambios.",
    "firma-invalidada":
      "Tu PDF tenía una firma digital y en el archivo comprimido ya no es válida. Si necesitas la firma, usa el original.",
  } satisfies Record<Aviso, string>,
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
    comprimir: {
      nombre: "Comprimir PDF",
      descripcion:
        "Reduce lo que pesa un PDF bajando la resolución de sus imágenes. Elige entre tres niveles.",
    },
    "ejemplo-navegador": {
      nombre: "Ejemplo en el navegador",
      descripcion:
        "Devuelve el mismo PDF que recibe. Sirve para probar el flujo.",
    },
  },
  /** Opciones propias de cada herramienta. */
  opciones: {
    comprimir: {
      titulo: "Nivel de compresión",
      /** Lo que conviene saber antes de subir; `paginas` es el máximo de la ficha. */
      antesDeSubir: (paginas: number) =>
        `No admite PDF protegidos con contraseña ni de más de ${paginas} páginas. Si tu PDF tiene una firma digital, en el comprimido deja de ser válida.`,
      niveles: {
        baja: {
          nombre: "Baja",
          descripcion:
            "Reduce las imágenes de más resolución a unos 300 ppp. Apenas se nota; sirve para imprimir.",
        },
        media: {
          nombre: "Media",
          descripcion:
            "Reduce las imágenes de más resolución a unos 150 ppp. Se lee bien en pantalla.",
        },
        alta: {
          nombre: "Alta",
          descripcion:
            "Reduce las imágenes de más resolución a unos 72 ppp. El archivo más pequeño; las imágenes pierden detalle.",
        },
      },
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
    "demasiadas-paginas":
      "Entre todos los archivos hay más páginas de las que admite esta herramienta.",
    "pdf-protegido": `Uno de los PDF está protegido con contraseña. ${consejos.protegido}`,
    "pdf-danado": `Uno de los archivos está dañado o no es un PDF válido. ${consejos.danado}`,
    "sin-paginas": "Los archivos elegidos no tienen ninguna página.",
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
