"""Convertir un PDF a Markdown con PyMuPDF4LLM (modo Rápido)."""

from navaja_api.herramientas.pdf_a_markdown.herramienta import (
    Enlaces,
    Imagenes,
    Opciones,
    PdfAMarkdown,
)

pdf_a_markdown = PdfAMarkdown()

__all__ = ["Enlaces", "Imagenes", "Opciones", "PdfAMarkdown", "pdf_a_markdown"]
