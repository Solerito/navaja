"""Pruebas de la herramienta de ejemplo del servidor."""

from collections.abc import Callable
from pathlib import Path

from navaja_api.herramientas.contrato import ejecutar_herramienta
from navaja_api.herramientas.ejemplo_servidor import Opciones, ejemplo_servidor

CrearPdf = Callable[..., Path]


def test_la_copia_tiene_los_mismos_bytes(pdf_de_prueba: CrearPdf, carpeta_trabajo: Path) -> None:
    original = pdf_de_prueba("informe.pdf", tamano=4096)

    resultado = ejecutar_herramienta(ejemplo_servidor, [original], carpeta_trabajo, Opciones())

    assert resultado.ruta.read_bytes() == original.read_bytes()
    assert resultado.ruta == (carpeta_trabajo / "resultado.pdf").resolve()
    assert resultado.tipo_mime == "application/pdf"
    assert resultado.nombre_sugerido == "copia.pdf"
