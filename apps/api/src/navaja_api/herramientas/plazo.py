"""El tiempo que le queda al trabajo en curso.

El servidor mata el proceso del trabajo al pasarse de su tiempo máximo: el de la ficha de la
herramienta (`Limites.tiempo_maximo_s`) si lo pone; si no, el del servidor
(`NAVAJA_TIEMPO_MAXIMO_S`). Una herramienta que lanza un programa le pone un tope algo menor
con `tiempo_restante`, para poder limpiar lo que deje a medias y responder `tiempo-agotado`
ella misma. El proceso del trabajo fija el plazo al arrancar (`fijar_plazo`) con ese mismo
tiempo; sin él (en las pruebas que llaman a la herramienta directamente), vale el tiempo
máximo por defecto del servidor.
"""

import time

from navaja_api.config import TIEMPO_MAXIMO_S_POR_DEFECTO

_fin: float | None = None


def fijar_plazo(segundos: float) -> None:
    """Lo llama el proceso del trabajo al arrancar, con el tiempo máximo configurado."""
    global _fin
    _fin = time.monotonic() + segundos


def tiempo_restante() -> float:
    """Segundos que le quedan al trabajo (nunca negativos)."""
    if _fin is None:
        return float(TIEMPO_MAXIMO_S_POR_DEFECTO)
    return max(_fin - time.monotonic(), 0.0)
