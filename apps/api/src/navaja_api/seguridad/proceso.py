"""Endurecimiento del propio proceso del servidor."""

import contextlib
import ctypes
import sys

PR_SET_DUMPABLE = 4


def impedir_volcados() -> bool:
    """Marca el servidor como no volcable (Linux): ni volcados de memoria ni `ptrace` de otros
    procesos del mismo usuario. Tiene en memoria los trozos de las subidas en curso.

    Devuelve si se ha podido; en otro sistema o si falla, sigue sin él.
    """
    if sys.platform != "linux":
        return False
    with contextlib.suppress(OSError, AttributeError):
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) == 0
    return False
