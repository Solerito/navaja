import type {
  Aviso,
  CodigoError,
  Donde,
  EtapaServidor,
} from "@/herramientas/tipos";

/**
 * Nombre de archivo entre comillas y aislado (U+2068 y U+2069): un nombre con
 * caracteres de derecha a izquierda (U+202E) no da la vuelta al resto del
 * mensaje.
 */
const nombreAislado = (nombre: string) => `«\u2068${nombre}\u2069»`;

/**
 * El archivo en un mensaje de error. Con `posicion` (desde 1; solo cuando el
 * nombre se repite en la lista), también dice cuál es.
 */
const archivoEnError = (nombre: string, posicion?: number) =>
  posicion === undefined
    ? nombreAislado(nombre)
    : `${nombreAislado(nombre)} (el ${posicion}.º de la lista)`;

/** Lo que hay que hacer con cada error, con o sin el nombre del archivo. */
const consejos = {
  protegido:
    "Quítale la protección con el programa con el que se protegió, o pide una copia sin ella a quien te lo envió, y vuelve a intentarlo con esa copia.",
  danado:
    "Prueba a abrirlo y guardarlo de nuevo como PDF, o vuelve a empezar sin él.",
  memoria: "con menos archivos a la vez o en un equipo con más memoria.",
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
    /** `total` es el tamaño máximo sumando todos los archivos, si lo hay. */
    limites: (
      minimo: number,
      maximo: number,
      tamano: string,
      paginas: number,
      total?: string,
    ) => {
      if (maximo === 1) {
        return `Un PDF de hasta ${tamano} y ${paginas} páginas.`;
      }
      const cantidad =
        minimo === maximo ? `${maximo} PDF` : `De ${minimo} a ${maximo} PDF`;
      const peso =
        total === undefined
          ? `de hasta ${tamano} cada uno`
          : `de hasta ${tamano} cada uno y ${total} en total`;
      return `${cantidad}, ${peso}, con ${paginas} páginas como mucho entre todos.`;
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
    movido: (nombre: string, posicion: number, total: number) =>
      `${nombre} está ahora en la posición ${posicion} de ${total}.`,
    sinMover: (nombre: string, posicion: number, total: number) =>
      `${nombre} sigue en la posición ${posicion} de ${total}.`,
    tituloRechazos: "Algunos archivos no se han añadido",
    rechazos: {
      noEsPdf: (nombre: string) => `${nombreAislado(nombre)} no es un PDF.`,
      demasiadoGrande: (nombre: string, maximo: string) =>
        `${nombreAislado(nombre)} pesa más de ${maximo}, el máximo por archivo.`,
      ilegible: (nombre: string) =>
        `No se ha podido leer ${nombreAislado(nombre)}.`,
      totalDemasiadoGrande: (nombre: string, maximo: string) =>
        `${nombreAislado(nombre)} no cabe: entre todos, los archivos pasarían de ${maximo}.`,
      demasiados: (maximo: number) =>
        maximo === 1
          ? "Esta herramienta admite un solo archivo; se ha quedado el primero."
          : `Esta herramienta admite como mucho ${maximo} archivos; el resto no se ha añadido.`,
    },
    /** Aviso, no bloqueo: se puede procesar igual. `total` ya va formateado. */
    avisoMemoria: (total: string, cantidad: number) =>
      cantidad === 1
        ? `El archivo pesa ${total}: puede ser demasiado para la memoria de este dispositivo. Puedes intentarlo; si falla, prueba en un equipo con más memoria.`
        : `Entre todos pesan ${total}: puede ser demasiado para la memoria de este dispositivo. Puedes intentarlo; si falla, prueba ${consejos.memoria}`,
  },
  /** Lista con miniaturas que se ordena arrastrando o con botones. */
  orden: {
    titulo: "Orden de los archivos",
    instrucciones:
      "Se unen de arriba abajo. Para cambiar el orden, arrastra cada archivo por el asa o usa las flechas.",
    asa: (nombre: string, posicion: number, total: number) =>
      `Mover ${nombre} (${posicion} de ${total})`,
    /** Sustituye a «sortable», el rol en inglés que dnd-kit pone por defecto. */
    rolAsa: "asa para ordenar",
    subir: (nombre: string, posicion: number, total: number) =>
      `Subir ${nombre} (${posicion} de ${total})`,
    bajar: (nombre: string, posicion: number, total: number) =>
      `Bajar ${nombre} (${posicion} de ${total})`,
    /** El lector de pantalla lo lee al llegar al asa. */
    instruccionesLector:
      "Para mover el archivo con el teclado, pulsa espacio o intro para cogerlo, muévelo con las flechas arriba y abajo y vuelve a pulsar espacio o intro para soltarlo. Escape cancela el movimiento.",
    anuncios: {
      cogido: (nombre: string, posicion: number, total: number) =>
        `Has cogido ${nombre}, en la posición ${posicion} de ${total}.`,
      encima: (nombre: string, posicion: number, total: number) =>
        `${nombre} irá a la posición ${posicion} de ${total}.`,
      fuera: (nombre: string) => `${nombre} está fuera de la lista.`,
      cancelado: (nombre: string, posicion: number, total: number) =>
        `Movimiento cancelado. ${nombre} sigue en la posición ${posicion} de ${total}.`,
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
    cancelar: "Cancelar",
    cancelado: "Cancelado. Los archivos siguen elegidos.",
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
      "Un PDF de los que has elegido tenía una firma digital y en el resultado ya no es válida. Si necesitas la firma, usa el original.",
    "imagenes-omitidas":
      "Algunas imágenes del PDF no están en el resultado: eran demasiadas o demasiado grandes, o no se han podido extraer.",
    "paginas-escaneadas":
      "Algunas páginas del PDF parecen escaneadas: son imágenes y esta herramienta no lee su texto (no hace OCR). Falta el texto de esas páginas.",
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
        "Se procesa en nuestro servidor. El archivo y el resultado se borran al descargarlo, al cancelar o, como mucho, a los 15 minutos.",
      "servidor-ia": "Se envía a un servicio externo de IA.",
    } satisfies Record<Donde, string>,
  },
  /** Nombre y descripción de cada herramienta, por su id. */
  herramientas: {
    unir: {
      nombre: "Unir PDF",
      descripcion:
        "Junta varios PDF en uno solo, en el orden que elijas. Arrastra o usa las flechas para ordenarlos.",
    },
    comprimir: {
      nombre: "Comprimir PDF",
      descripcion:
        "Reduce lo que pesa un PDF bajando la resolución de sus imágenes. Elige entre tres niveles.",
    },
    "pdf-a-markdown": {
      nombre: "PDF a Markdown",
      descripcion:
        "Convierte un PDF en texto Markdown, con sus títulos, listas, tablas sencillas e imágenes.",
    },
  },
  /** Opciones propias de cada herramienta. */
  opciones: {
    unir: {
      /** Lo que conviene saber antes de unir. */
      antesDeUnir:
        "No admite PDF protegidos con contraseña o con restricciones (de impresión, copia o edición). Si alguno de los PDF tiene una firma digital, en el unido deja de ser válida.",
    },
    comprimir: {
      titulo: "Nivel de compresión",
      /** Lo que conviene saber antes de subir; `paginas` es el máximo de la ficha. */
      antesDeSubir: (paginas: number) =>
        `No admite PDF protegidos con contraseña o con restricciones (de impresión, copia o edición) ni de más de ${paginas} páginas. Si tu PDF tiene una firma digital, en el comprimido deja de ser válida.`,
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
    "pdf-a-markdown": {
      /**
       * Lo que no admite el servidor; `paginas` es el máximo de la ficha. Qué
       * se descarga lo dice cada opción de «Imágenes».
       */
      antesDeSubir: (paginas: number) =>
        `No admite PDF protegidos con contraseña o con restricciones (de impresión, copia o edición) ni de más de ${paginas} páginas. Tampoco lee el texto de las imágenes (no hace OCR): un PDF escaneado, con todas sus páginas hechas de imágenes sin texto, no se convierte, y si solo lo son algunas, falta el texto de esas páginas.`,
      imagenes: {
        titulo: "Imágenes",
        valores: {
          incluir: {
            nombre: "Con imágenes",
            descripcion:
              "Descargarás un .zip con el .md y una carpeta con las imágenes. Si no se extrae ninguna, solo el .md.",
          },
          omitir: {
            nombre: "Sin imágenes",
            descripcion: "Descargarás solo el .md, sin imágenes. Tarda menos.",
          },
        },
      },
      enlaces: {
        titulo: "Enlaces a las imágenes",
        /** Por qué está desactivado el grupo cuando se omiten las imágenes. */
        sinImagenes: "Sin imágenes no hay enlaces que elegir.",
        valores: {
          estandar: {
            nombre: "Markdown estándar",
            descripcion:
              "Con la forma ![](carpeta/imagen.png), que funciona en cualquier editor de Markdown.",
          },
          obsidian: {
            nombre: "Obsidian",
            descripcion:
              "Con la forma ![[carpeta/imagen.png]], la de los enlaces internos de Obsidian.",
          },
        },
      },
    },
  },
  /** Vista previa del Markdown de un resultado y el botón de copiarlo. */
  vistaMarkdown: {
    titulo: "Vista previa",
    /** Nombre de la caja con desplazamiento que lleva el documento pintado. */
    contenido: "Vista previa del documento",
    preparando: "Preparando la vista previa…",
    noDisponible:
      "No se puede mostrar la vista previa de este resultado. La descarga funciona igual.",
    /** `caracteres` ya viene formateado en español. */
    recortada: (caracteres: string) =>
      `La vista previa muestra solo los primeros ${caracteres} caracteres; la descarga lo lleva entero.`,
    copiar: "Copiar Markdown",
    copiado: "Markdown copiado.",
    errorCopiar:
      "No se ha podido copiar: este navegador no deja usar el portapapeles aquí. Puedes descargar el archivo.",
    sinImagenesAlCopiar:
      "Al copiar solo va el texto: las imágenes están en el .zip.",
  },
  errores: {
    "sin-archivos":
      "Faltan archivos: elige los PDF que necesita esta herramienta.",
    "demasiados-archivos":
      "Has elegido más archivos de los que admite esta herramienta.",
    "no-es-pdf": "Uno de los archivos no es un PDF.",
    "demasiado-grande":
      "Uno de los archivos supera el tamaño máximo permitido.",
    "total-demasiado-grande":
      "Entre todos, los archivos pesan más de lo que admite esta herramienta.",
    "demasiadas-paginas":
      "Entre todos los archivos hay más páginas de las que admite esta herramienta.",
    "pdf-protegido":
      "Uno de los PDF está protegido con contraseña o con restricciones (de impresión, copia o edición). Quítale la protección con el programa con el que se protegió, o pide una copia sin ella a quien te lo envió, y vuelve a intentarlo.",
    "pdf-danado":
      "Uno de los archivos está dañado o no es un PDF válido. Prueba a abrirlo y guardarlo de nuevo como PDF.",
    "sin-paginas": "Los archivos elegidos no tienen ninguna página.",
    "pdf-escaneado":
      "Este PDF parece escaneado: sus páginas son imágenes y esta herramienta no lee el texto de las imágenes (no hace OCR). No hay nada que descargar.",
    "sin-memoria": `Este dispositivo se ha quedado sin memoria al procesar los archivos. Prueba ${consejos.memoria}`,
    "opciones-no-validas":
      "Las opciones elegidas no son válidas para esta herramienta.",
    "ia-no-disponible":
      "El servicio de IA no está disponible ahora mismo. Vuelve a intentarlo más tarde.",
    "ia-cupo-agotado":
      "El servicio de IA ha llegado a su límite de uso por ahora. Vuelve a intentarlo más tarde.",
    "ia-respuesta-no-valida":
      "El servicio de IA ha devuelto una respuesta que no se ha podido usar. Vuelve a intentarlo.",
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
  /**
   * Los mismos errores cuando se sabe qué archivo los causa. El nombre solo se
   * enseña en pantalla: no sale del navegador ni va en el mensaje del error.
   * `posicion` (desde 1) solo se pasa si otro archivo de la lista se llama
   * igual.
   */
  erroresDeArchivo: {
    "pdf-protegido": (nombre: string, posicion?: number) =>
      `${archivoEnError(nombre, posicion)} está protegido con contraseña, con restricciones (de impresión, copia o edición) o con certificado. ${consejos.protegido}`,
    "pdf-danado": (nombre: string, posicion?: number) =>
      `${archivoEnError(nombre, posicion)} está dañado o no es un PDF válido. ${consejos.danado}`,
  } satisfies Partial<
    Record<CodigoError, (nombre: string, posicion?: number) => string>
  >,
} as const;
