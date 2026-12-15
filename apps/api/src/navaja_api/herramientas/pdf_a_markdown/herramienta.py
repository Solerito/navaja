"""Convierte un PDF en Markdown: títulos, listas, tablas sencillas e imágenes.

Solo modo Rápido, con PyMuPDF4LLM en el servidor (`rapido.py`). Devuelve `documento.md` o,
si el PDF tiene imágenes que merezca extraer, `documento.zip` con `documento.md` y la carpeta
`imagenes-<id>/` (`<id>`, seis caracteres al azar nuevos en cada conversión), enlazadas con
rutas relativas.

Opciones:
- `enlaces`: `estandar` (`![](imagenes-<id>/imagen-001.png)`, que entiende cualquier editor) u
  `obsidian` (`![[imagenes-<id>/imagen-001.png]]`).
- `imagenes`: `incluir` (lo de arriba) u `omitir`: no se extrae ninguna imagen y el resultado es
  siempre `documento.md`, sin el aviso `imagenes-omitidas` (lo ha pedido el usuario).

Sin OCR: el modo Rápido no lee el texto de las imágenes. Un PDF escaneado entero (todas sus
páginas son una imagen, sin texto) falla con `pdf-escaneado` y no devuelve nada; si solo lo son
algunas páginas, el Markdown lleva el aviso `paginas-escaneadas`, que gana a `imagenes-omitidas`
y sale también con `omitir` (ver `rapido.py`).

Este módulo lo importan el registro y el proceso de la API: no carga PyMuPDF, PyMuPDF4LLM ni
onnxruntime. Los carga `rapido.convertir`, dentro de `ejecutar`, en el proceso del trabajo y
después de que este se aísle.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from navaja_api.herramientas.contrato import Entrada, Ficha, Limites, Resultado
from navaja_api.herramientas.pdf_a_markdown import rapido
from navaja_api.herramientas.pdf_a_markdown.rapido import Enlaces, Imagenes


class Opciones(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    enlaces: Enlaces = "estandar"
    imagenes: Imagenes = "incluir"


class PdfAMarkdown:
    ficha = Ficha(
        id="pdf-a-markdown",
        donde="servidor",
        entrada=Entrada(minimo_archivos=1, maximo_archivos=1),
        # 150 páginas y 240 s, no los 120 del servidor: con un hilo, el modelo de maquetación
        # tarda entre 0,4 s (página en blanco) y algo más de 1 s por página de texto denso
        # (300 páginas densas, unos 229 s).
        limites=Limites(
            tamano_maximo_bytes=50 * 1024 * 1024, paginas_maximas=150, tiempo_maximo_s=240
        ),
    )
    tipo_opciones = Opciones
    programas: tuple[str, ...] = ()

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: Opciones
    ) -> Resultado:
        return rapido.convertir(
            archivos[0],
            carpeta_trabajo,
            paginas_maximas=self.ficha.limites.paginas_maximas,
            enlaces=opciones.enlaces,
            con_imagenes=opciones.imagenes == "incluir",
        )
