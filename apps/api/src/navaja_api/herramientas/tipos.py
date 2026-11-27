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
    "opciones-no-validas",
    "tiempo-agotado",
    # Del proveedor de IA del modo Preciso (`navaja_api.ia`).
    "ia-no-disponible",
    "ia-cupo-agotado",
    "ia-respuesta-no-valida",
    "desconocido",
]

# Mensajes técnicos fijos, sin nombres de archivo. Los textos para el usuario viven en la web.
MENSAJES: dict[CodigoError, str] = {
    "sin-archivos": "Faltan archivos de entrada.",
    "demasiados-archivos": "Hay más archivos de los que admite la herramienta.",
    "no-es-pdf": "Un archivo no empieza por la cabecera de PDF.",
    "demasiado-grande": "Un archivo supera el tamaño máximo.",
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
