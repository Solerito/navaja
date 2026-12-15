"""Errores del proveedor de IA, con los mismos códigos que el resto de herramientas."""

from typing import Literal, Self

from navaja_api.herramientas.tipos import ErrorHerramienta

CodigoErrorIA = Literal[
    "ia-no-disponible",
    "ia-cupo-agotado",
    "ia-respuesta-no-valida",
    "tiempo-agotado",
]
"""Subconjunto de `CodigoError`: la web los traduce como los demás.

- `ia-no-disponible`: no hay clave, no responde, responde con un error (también 401 o 403, una
  clave mal puesta) o tarda más que el tiempo de una página.
- `ia-cupo-agotado`: responde 429 o 402.
- `ia-respuesta-no-valida`: responde 200 con algo que no se puede usar.
- `tiempo-agotado`: la conversión entera pasa de su tiempo máximo.
"""

# Los dos que dan paso al proveedor de reserva: con otro proveedor puede salir bien.
CODIGOS_CON_RESERVA: frozenset[CodigoErrorIA] = frozenset({"ia-no-disponible", "ia-cupo-agotado"})


class ErrorIA(ErrorHerramienta):
    """Fallo esperado del proveedor. Hereda de `ErrorHerramienta`: si sale de una herramienta,
    `ejecutar_herramienta` conserva su código.

    Nunca lleva la clave, la URL con datos, el cuerpo de la respuesta ni el contenido de la
    página: el mensaje sale de `MENSAJES` y solo se añade el estado HTTP, un número.
    """

    codigo: CodigoErrorIA

    def __init__(self, codigo: CodigoErrorIA, estado_http: int | None = None) -> None:
        super().__init__(codigo)
        self.codigo = codigo
        self.estado_http = estado_http
        """Estado HTTP de la respuesta, si la hubo. Solo para el script de la tarea 15: el
        registro del servidor no lo guarda."""

    def __reduce__(self) -> tuple[type[Self], tuple[CodigoErrorIA, int | None]]:  # type: ignore[override]
        return (type(self), (self.codigo, self.estado_http))


class Cancelado(Exception):
    """La conversión se ha cancelado (por ejemplo, porque el trabajo ha caducado)."""

    def __init__(self) -> None:
        super().__init__("La conversión se ha cancelado.")
