"""Estados de un trabajo y códigos de error que puede devolver la API."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

from navaja_api.herramientas.contrato import Resultado
from navaja_api.herramientas.tipos import CodigoError, Donde

EstadoTrabajo = Literal["en-cola", "procesando", "terminado", "error"]

# Los de la herramienta más los del sistema de trabajos y de la API. La web traduce los que
# sabe explicar (mismos literales en `apps/web/src/herramientas/tipos.ts`); el resto son fallos
# de programación y los muestra como «desconocido».
CodigoErrorApi = (
    CodigoError
    | Literal[
        "subida-lenta",
        "cola-llena",
        "trabajo-no-encontrado",
        "trabajo-no-terminado",
        "herramienta-no-encontrada",
        "tipo-no-admitido",
        "ruta-no-encontrada",
        "metodo-no-admitido",
    ]
)

CODIGOS_HERRAMIENTA: frozenset[str] = frozenset(get_args(CodigoError))


@dataclass(eq=False)
class Trabajo:
    """Un trabajo en memoria. Solo lo tocan el bucle de eventos y la cola, nunca otro hilo."""

    id: str
    carpeta: Path
    funcion: Callable[..., object]
    """Lo que se ejecuta en el proceso aparte. Debe poder enviarse a otro proceso (pickle)."""
    argumentos: tuple[object, ...]
    creado: float
    herramienta: str = ""
    donde: Donde = "servidor"
    tamano_bytes: int = 0
    tiempo_maximo_s: float | None = None
    """El de la ficha de la herramienta, si lo pone; si no (`None`), la cola usa el del
    servidor."""
    paginas: int | None = None
    """Hoy siempre `None` (la bitácora escribe `-`): las páginas se cuentan en el proceso del
    trabajo, que aún no se las devuelve al servidor."""
    estado: EstadoTrabajo = "en-cola"
    codigo: CodigoErrorApi | None = None
    progreso: float | None = None
    """Fracción entre 0 y 1 si la herramienta la da; hoy ninguna la da."""
    resultado: Resultado | None = None
    duracion_s: float | None = None
    iniciado: float | None = None
    """Cuándo empezó a procesarse (reloj de la cola); `None` mientras espera."""
    cancelado: bool = False
    descargado: bool = False
