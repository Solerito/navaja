"""Registro de actividad de los trabajos.

Solo herramienta, tamaño, páginas, duración y resultado. Nunca el nombre del archivo (el
servidor ni lo recibe), su contenido, las opciones ni el id del trabajo, que sirve de llave
para descargar el resultado.
"""

import logging
import sys

registro = logging.getLogger("navaja.trabajos")


def configurar_bitacora() -> None:
    """Saca el registro por la salida de errores. uvicorn solo configura sus propios registros."""
    if registro.handlers:
        return
    manejador = logging.StreamHandler(sys.stderr)
    manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    registro.addHandler(manejador)
    registro.setLevel(logging.INFO)


def registrar_trabajo(
    *,
    herramienta: str,
    tamano_bytes: int,
    paginas: int | None,
    duracion_s: float | None,
    resultado: str,
) -> None:
    """`herramienta` debe ser el id de una herramienta del registro, nunca lo que llegue sin
    comprobar; `resultado`, «terminado» o un código de error."""
    registro.info(
        "trabajo herramienta=%s tamano=%d paginas=%s duracion=%s resultado=%s",
        herramienta,
        tamano_bytes,
        "-" if paginas is None else paginas,
        "-" if duracion_s is None else f"{duracion_s:.2f}",
        resultado,
    )
