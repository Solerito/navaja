"""Tipos básicos del contrato, sin dependencias internas (simétrico a `tipos.ts` de la web).

La validación y el contrato los importan de aquí, así no hay ciclo de importación.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# El servidor nunca ejecuta herramientas de navegador. Mismos literales que en la web.
Donde = Literal["servidor", "servidor-ia"]

CodigoError = Literal[
    "sin-archivos",
    "demasiados-archivos",
    "no-es-pdf",
    "demasiado-grande",
    "demasiadas-paginas",
    "pdf-protegido",
    "pdf-danado",
    "sin-paginas",
    "pdf-escaneado",
    "opciones-no-validas",
    "tiempo-agotado",
    # Del proveedor de IA del modo Preciso (`navaja_api.ia`).
    "ia-no-disponible",
    "ia-cupo-agotado",
    "ia-respuesta-no-valida",
    "desconocido",
]

# Avisos que acompañan a un resultado correcto, para que la web los explique (mismos literales
# en `apps/web/src/herramientas/tipos.ts`):
# - «original-devuelto»: el resultado no mejoraba el archivo (comprimido pesaba lo mismo o más,
#   o se dejaba páginas por el camino) y se devuelve el original sin cambios.
# - «firma-invalidada»: la entrada tenía una firma digital y el resultado es un PDF reescrito,
#   en el que la firma ya no vale.
# - «imagenes-omitidas»: el Markdown no lleva todas las imágenes del PDF (pasaban de los topes
#   de número o de tamaño, o no se han podido extraer).
# - «paginas-escaneadas»: algunas páginas del PDF parecen escaneadas (son una imagen, sin texto)
#   y su texto no está en el Markdown, porque el modo Rápido no lee el texto de las imágenes.
Aviso = Literal["original-devuelto", "firma-invalidada", "imagenes-omitidas", "paginas-escaneadas"]

# Mensajes técnicos fijos, sin nombres de archivo. Los textos para el usuario viven en la web.
MENSAJES: dict[CodigoError, str] = {
    "sin-archivos": "Faltan archivos de entrada.",
    "demasiados-archivos": "Hay más archivos de los que admite la herramienta.",
    "no-es-pdf": "Un archivo no empieza por la cabecera de PDF.",
    "demasiado-grande": "Un archivo supera el tamaño máximo.",
    "demasiadas-paginas": "Los archivos suman más páginas de las que admite la herramienta.",
    "pdf-protegido": "Un archivo está cifrado (con contraseña de apertura o con restricciones).",
    "pdf-danado": "Un archivo está dañado o no es un PDF que se pueda leer.",
    "sin-paginas": "Los archivos no tienen ninguna página.",
    "pdf-escaneado": "El PDF es un escaneado: sus páginas son imágenes sin texto que leer.",
    "opciones-no-validas": "Las opciones no son válidas para la herramienta.",
    "tiempo-agotado": "La herramienta ha pasado de su tiempo máximo.",
    "ia-no-disponible": "El proveedor de IA no está disponible.",
    "ia-cupo-agotado": "El proveedor de IA no admite más peticiones por ahora.",
    "ia-respuesta-no-valida": "El proveedor de IA ha devuelto una respuesta que no se puede usar.",
    "desconocido": "La herramienta ha fallado.",
}


class ErrorHerramienta(Exception):
    """Fallo esperado de una herramienta.

    El mensaje sale siempre de `MENSAJES`: así nunca puede llevar rutas ni nombres de archivo.
    """

    def __init__(self, codigo: CodigoError) -> None:
        self.codigo: CodigoError = codigo
        self.mensaje = MENSAJES[codigo]
        super().__init__(self.mensaje)

    def __reduce__(self) -> tuple[type[Self], tuple[CodigoError]]:
        # Los trabajos van en otro proceso: se reconstruye solo a partir del código.
        return (type(self), (self.codigo,))


class Limites(BaseModel):
    model_config = ConfigDict(frozen=True)

    tamano_maximo_bytes: int = Field(gt=0)
    paginas_maximas: int = Field(gt=0)
    tiempo_maximo_s: float | None = Field(default=None, gt=0)
    """Tiempo máximo de un trabajo de esta herramienta. Si la ficha lo pone, manda sobre el del
    servidor (`NAVAJA_TIEMPO_MAXIMO_S`); si no, vale el del servidor. La cola lo usa para matar
    el proceso y el proceso del trabajo, para `tiempo_restante`."""


class Entrada(BaseModel):
    model_config = ConfigDict(frozen=True)

    minimo_archivos: int = Field(gt=0)
    maximo_archivos: int = Field(gt=0)

    @model_validator(mode="after")
    def _minimo_no_supera_maximo(self) -> Self:
        if self.minimo_archivos > self.maximo_archivos:
            raise ValueError("minimo_archivos no puede ser mayor que maximo_archivos")
        return self


class Ficha(BaseModel):
    """Qué acepta una herramienta y con qué límites. Sin textos visibles."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    donde: Donde
    entrada: Entrada
    limites: Limites
