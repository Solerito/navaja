"""Escritura de la subida en la carpeta del trabajo, por trozos y con tope.

Sin `python-multipart` ni `UploadFile`: Starlette guardaría en `/tmp` lo que pasara de 1 MB.
El cuerpo de la petición es el PDF tal cual y se escribe directamente donde va.
"""

from collections.abc import AsyncIterator
from pathlib import Path


class SubidaDemasiadoGrande(Exception):
    """El cuerpo ha pasado del tope; se ha dejado de leer en ese momento."""


async def guardar_subida(trozos: AsyncIterator[bytes], destino: Path, limite_bytes: int) -> int:
    """Escribe los trozos en `destino` (que no debe existir) y devuelve los bytes escritos.

    Lanza `SubidaDemasiadoGrande` en cuanto se pasa de `limite_bytes`, sin leer el resto. Lo
    escrito hasta entonces queda en `destino`: quien llama borra la carpeta del trabajo.
    """
    total = 0
    with destino.open("xb") as archivo:
        async for trozo in trozos:
            total += len(trozo)
            if total > limite_bytes:
                raise SubidaDemasiadoGrande
            archivo.write(trozo)
    return total
