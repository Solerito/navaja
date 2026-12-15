"""Envío página a página: llama al proveedor con cada página, de una en una, informa del
progreso, respeta el tiempo máximo de la conversión y se puede cancelar.

No renderiza el PDF: recibe las páginas ya hechas (las renderiza la tarea 17, con PyMuPDF). Es
síncrono y bloquea mientras espera al proveedor: desde el bucle de eventos del servidor se
llama con `asyncio.to_thread`, y se cancela con el `threading.Event`.

Registra una línea por conversión: proveedor, páginas, duración y resultado. Nunca el
contenido de las páginas ni la respuesta.
"""

import logging
import math
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from navaja_api.ia.errores import Cancelado, ErrorIA
from navaja_api.ia.limpieza import limpiar_respuesta
from navaja_api.ia.proveedor import Pagina, ProveedorIA, Respuesta

# Cuelga de `navaja.trabajos` para salir por el mismo manejador (`configurar_bitacora`).
registro = logging.getLogger("navaja.trabajos.ia")


@dataclass(frozen=True)
class ResultadoConversion:
    paginas: tuple[str, ...] = field(repr=False)
    """El Markdown limpio de cada página, en orden."""
    proveedores: tuple[str, ...]
    """Los que han respondido, en el orden en que lo hicieron (`nvidia`, `gemini`)."""


def convertir_paginas(
    paginas: Sequence[Pagina],
    proveedor: ProveedorIA,
    *,
    tiempo_maximo_s: float,
    al_progresar: Callable[[int, int], None] | None = None,
    cancelar: threading.Event | None = None,
) -> ResultadoConversion:
    """Convierte las páginas en orden, una petición cada vez.

    - `al_progresar(hechas, total)` se llama tras cada página.
    - Si la conversión pasa de `tiempo_maximo_s`, lanza `ErrorIA("tiempo-agotado")`.
    - Si se activa `cancelar`, lanza `Cancelado` antes de la siguiente página o durante la
      lectura de la respuesta. Lo que esté esperando la primera respuesta dura como mucho el
      tiempo de una petición.
    - Un fallo del proveedor o de la limpieza lanza su `ErrorIA`: no se devuelve un documento
      a medias.
    """
    if not math.isfinite(tiempo_maximo_s) or tiempo_maximo_s <= 0:
        raise ValueError("El tiempo máximo debe ser un número mayor que cero.")
    total = len(paginas)
    inicio = time.monotonic()
    limite = inicio + tiempo_maximo_s
    textos: list[str] = []
    proveedores: list[str] = []
    enviadas = 0
    resultado = "desconocido"
    try:
        for pagina in paginas:
            if cancelar is not None and cancelar.is_set():
                raise Cancelado
            if time.monotonic() >= limite:
                raise ErrorIA("tiempo-agotado")
            enviadas += 1
            respuesta = _una_pagina(proveedor, pagina, limite, cancelar)
            textos.append(limpiar_respuesta(respuesta.texto))
            if respuesta.proveedor not in proveedores:
                proveedores.append(respuesta.proveedor)
            if al_progresar is not None:
                al_progresar(len(textos), total)
        resultado = "terminado"
        return ResultadoConversion(tuple(textos), tuple(proveedores))
    except Cancelado:
        resultado = "cancelado"
        raise
    except ErrorIA as error:
        resultado = error.codigo
        raise
    finally:
        _registrar(
            proveedores=proveedores,
            paginas=total,
            enviadas=enviadas,
            duracion_s=time.monotonic() - inicio,
            resultado=resultado,
        )


def _una_pagina(
    proveedor: ProveedorIA, pagina: Pagina, limite: float, cancelar: threading.Event | None
) -> Respuesta:
    try:
        return proveedor.convertir_pagina(pagina, limite=limite, cancelar=cancelar)
    except ErrorIA:
        # Si el plazo que ha vencido es el de toda la conversión, el fallo es ese.
        if time.monotonic() < limite:
            raise
    raise ErrorIA("tiempo-agotado")


def _registrar(
    *, proveedores: list[str], paginas: int, enviadas: int, duracion_s: float, resultado: str
) -> None:
    """`proveedores` son nombres fijos; `resultado`, «terminado», «cancelado» o un código."""
    registro.info(
        "ia proveedor=%s paginas=%d enviadas=%d duracion=%.2f resultado=%s",
        ",".join(proveedores) or "-",
        paginas,
        enviadas,
        duracion_s,
        resultado,
    )
