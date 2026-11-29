"""Copia el PDF de entrada. Prueba el flujo; se retirará con la primera herramienta real."""

import shutil
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from navaja_api.herramientas.contrato import Entrada, Ficha, Limites, Resultado


class Opciones(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EjemploServidor:
    ficha = Ficha(
        id="ejemplo-servidor",
        donde="servidor",
        entrada=Entrada(minimo_archivos=1, maximo_archivos=1),
        limites=Limites(tamano_maximo_bytes=50 * 1024 * 1024, paginas_maximas=300),
    )
    tipo_opciones = Opciones
    programas: tuple[str, ...] = ()

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: Opciones
    ) -> Resultado:
        destino = carpeta_trabajo / "resultado.pdf"
        shutil.copyfile(archivos[0], destino)
        # Nombre fijo: el servidor no reutiliza el nombre original del archivo.
        return Resultado(ruta=destino, tipo_mime="application/pdf", nombre_sugerido="copia.pdf")
