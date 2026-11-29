"""La subida se corta en cuanto pasa del tope, sin leer el resto."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from navaja_api.trabajos.subida import SubidaDemasiadoGrande, guardar_subida


class _Trozos:
    """Cuerpo de petición falso que cuenta cuántos trozos se han leído."""

    def __init__(self, cantidad: int, tamano: int) -> None:
        self.cantidad = cantidad
        self.tamano = tamano
        self.leidos = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self.cantidad):
            self.leidos += 1
            yield b"x" * self.tamano


def test_escribe_todo_si_cabe(tmp_path: Path) -> None:
    destino = tmp_path / "entrada.pdf"
    total = asyncio.run(guardar_subida(aiter(_Trozos(4, 100)), destino, 400))
    assert total == 400
    assert destino.read_bytes() == b"x" * 400


def test_corta_durante_la_subida(tmp_path: Path) -> None:
    trozos = _Trozos(1000, 100)
    with pytest.raises(SubidaDemasiadoGrande):
        asyncio.run(guardar_subida(aiter(trozos), tmp_path / "entrada.pdf", 250))
    # Al tercer trozo pasa de 250: no se leen los 997 restantes.
    assert trozos.leidos == 3
    # Lo escrito no pasa del tope.
    assert (tmp_path / "entrada.pdf").stat().st_size <= 250


def test_no_sobrescribe_un_archivo_existente(tmp_path: Path) -> None:
    destino = tmp_path / "entrada.pdf"
    destino.write_bytes(b"otro")
    with pytest.raises(FileExistsError):
        asyncio.run(guardar_subida(aiter(_Trozos(1, 1)), destino, 10))
    assert destino.read_bytes() == b"otro"
