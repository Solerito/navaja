"""Convierte un PDF en Markdown: títulos, listas, tablas sencillas e imágenes.

Solo modo Rápido, con PyMuPDF4LLM en el servidor (`rapido.py`). Devuelve `documento.md` o,
si el PDF tiene imágenes que merezca extraer, `documento.zip` con `documento.md` y la carpeta
`imagenes/`, enlazadas con Markdown estándar y rutas relativas.

Este módulo lo importan el registro y el proceso de la API: no carga PyMuPDF, PyMuPDF4LLM ni
onnxruntime. Los carga `rapido.convertir`, dentro de `ejecutar`, en el proceso del trabajo y
después de que este se aísle.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from navaja_api.herramientas.contrato import Entrada, Ficha, Limites, Resultado
from navaja_api.herramientas.pdf_a_markdown import rapido


class Opciones(BaseModel):
    """Sin opciones todavía (la tarea 13 añade el tipo de enlace y «solo .md»)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class PdfAMarkdown:
    ficha = Ficha(
        id="pdf-a-markdown",
        donde="servidor",
        entrada=Entrada(minimo_archivos=1, maximo_archivos=1),
        # 240 s y no los 120 del servidor: con un hilo, el modelo de maquetación tarda medio
        # segundo largo por página de texto denso, y 300 páginas no caben en 120 s.
        limites=Limites(
            tamano_maximo_bytes=50 * 1024 * 1024, paginas_maximas=300, tiempo_maximo_s=240
        ),
    )
    tipo_opciones = Opciones
    programas: tuple[str, ...] = ()

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: Opciones
    ) -> Resultado:
        return rapido.convertir(
            archivos[0], carpeta_trabajo, paginas_maximas=self.ficha.limites.paginas_maximas
        )
