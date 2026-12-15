"""Comprimir un PDF con Ghostscript en tres niveles."""

from navaja_api.herramientas.comprimir.herramienta import Comprimir, Nivel, Opciones

comprimir = Comprimir()

__all__ = ["Comprimir", "Nivel", "Opciones", "comprimir"]
