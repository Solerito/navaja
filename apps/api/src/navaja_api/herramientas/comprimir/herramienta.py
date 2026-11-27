"""Comprime un PDF con Ghostscript. Si el resultado no pesa menos, devuelve el original.

Tres niveles, con los ajustes de `pdfwrite` que trae Ghostscript (`-dPDFSETTINGS`): cada uno
baja la resolución de las imágenes por encima de un umbral y las vuelve a comprimir, y también
comprime fuentes y quita lo repetido. Se usan tal cual, sin ajustes propios, porque están
probados en muchos PDF y se pueden explicar en una línea:

- `baja` → `/printer`: las imágenes de más resolución, a unos 300 ppp. Pensado para imprimir;
  apenas se nota.
- `media` → `/ebook`: a unos 150 ppp. Se lee bien en pantalla; es el nivel por defecto.
- `alta` → `/screen`: a unos 72 ppp. El archivo más pequeño; las imágenes pierden detalle.

Ghostscript se lanza siempre con `-dSAFER` (sin acceso a archivos fuera de los suyos ni a
otros programas), por `subprocess` con una lista de argumentos (nunca con shell), sin entrada
y con la salida a `/dev/null`: puede llevar trozos del contenido. Su entorno solo lleva `PATH`
y los temporales en la carpeta del trabajo; en particular, nunca `GS_OPTIONS`, que le
añadiría opciones.

Si el resultado no cabe en el tope de tamaño de archivo del trabajo (`RLIMIT_FSIZE`), el
kernel mata a Ghostscript con SIGXFSZ: también entonces se devuelve el original.
"""

import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from navaja_api.herramientas.contrato import (
    Entrada,
    ErrorHerramienta,
    Ficha,
    Limites,
    Resultado,
)
from navaja_api.herramientas.plazo import tiempo_restante
from navaja_api.seguridad.validacion import CABECERA_PDF

Nivel = Literal["baja", "media", "alta"]

AJUSTES: dict[Nivel, str] = {"baja": "/printer", "media": "/ebook", "alta": "/screen"}

PROGRAMA = "gs"
# Ghostscript para este margen antes de que se acabe el tiempo del trabajo, que es el que
# manda: así la herramienta borra la salida a medias y responde `tiempo-agotado` ella misma.
MARGEN_TIEMPO_S = 10
# Código de salida de un programa matado por SIGXFSZ (25 en Linux; Windows no tiene la señal).
_MUERTO_POR_TAMANO = -getattr(signal, "SIGXFSZ", 25)
# Nombres fijos en la carpeta del trabajo; la descarga lleva el nombre sugerido.
NOMBRE_SALIDA = "comprimido.pdf"
NOMBRE_ORIGINAL = "original.pdf"


class Opciones(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    nivel: Nivel = "media"


def tiempo_maximo_s() -> float:
    """Tope para Ghostscript: lo que le queda al trabajo menos un margen (o la mitad, si queda
    poco)."""
    restante = tiempo_restante()
    return max(restante - MARGEN_TIEMPO_S, restante / 2)


def _entorno(carpeta: Path) -> dict[str, str]:
    """Lo mínimo para que arranque, con los temporales en la carpeta del trabajo.

    Repite a propósito lo que ya hace `aislar_entorno` en el proceso del trabajo: es una
    defensa más por si la herramienta se ejecuta en otro sitio o aquel cambia."""
    entorno = {
        nombre: os.environ[nombre] for nombre in ("PATH", "SYSTEMROOT") if nombre in os.environ
    }
    for nombre in ("TMPDIR", "TEMP", "TMP", "HOME"):
        entorno[nombre] = str(carpeta)
    entorno["LC_ALL"] = "C"
    return entorno


def _es_pdf(ruta: Path) -> bool:
    try:
        with ruta.open("rb") as archivo:
            return archivo.read(len(CABECERA_PDF)) == CABECERA_PDF
    except OSError:
        return False


def _es_la_entrada(ruta: Path, entrada: Path) -> bool:
    """Si `ruta` es el propio archivo de entrada (también con otro nombre, por un enlace)."""
    try:
        return os.path.samefile(ruta, entrada)
    except OSError:
        return False


def _ruta_de_salida(carpeta: Path, entrada: Path) -> Path:
    """`comprimido.pdf`, u otro nombre si ese es la propia entrada: Ghostscript la pisaría
    mientras la lee."""
    salida = carpeta / NOMBRE_SALIDA
    numero = 1
    while _es_la_entrada(salida, entrada):
        numero += 1
        salida = carpeta / f"{Path(NOMBRE_SALIDA).stem}-{numero}.pdf"
    return salida


def _devolver_original(entrada: Path, carpeta: Path) -> Path:
    """El original, con su nombre fijo en la carpeta del trabajo.

    Con un enlace duro no ocupa más memoria: la entrada se borra al terminar y el contenido
    sigue en `original.pdf`. Si no se puede (otro sistema de archivos), se copia. Si la
    entrada ya es `original.pdf`, se devuelve tal cual: borrarla para enlazarla la perdería.
    """
    destino = carpeta / NOMBRE_ORIGINAL
    if _es_la_entrada(destino, entrada):
        return destino
    destino.unlink(missing_ok=True)
    try:
        os.link(entrada, destino)
    except OSError:
        shutil.copyfile(entrada, destino)
    return destino


class Comprimir:
    ficha = Ficha(
        id="comprimir",
        donde="servidor",
        entrada=Entrada(minimo_archivos=1, maximo_archivos=1),
        # Las páginas se cuentan en la tarea 11 (pikepdf); hasta entonces no se despliega.
        limites=Limites(tamano_maximo_bytes=50 * 1024 * 1024, paginas_maximas=300),
    )
    tipo_opciones = Opciones
    programas: tuple[str, ...] = (PROGRAMA,)

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: Opciones
    ) -> Resultado:
        programa = shutil.which(PROGRAMA)
        if programa is None:
            raise ErrorHerramienta("desconocido")
        entrada = archivos[0]
        salida = _ruta_de_salida(carpeta_trabajo, entrada)
        argumentos = [
            programa,
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-dQUIET",
            "-sDEVICE=pdfwrite",
            f"-dPDFSETTINGS={AJUSTES[opciones.nivel]}",
            # En el nombre de salida, «%d» y compañía serían un archivo por página.
            "-sOutputFile=" + str(salida).replace("%", "%%"),
            "-f",
            str(entrada),
        ]
        try:
            proceso = subprocess.run(
                argumentos,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=carpeta_trabajo,
                env=_entorno(carpeta_trabajo),
                timeout=tiempo_maximo_s(),
                check=False,
            )
        except subprocess.TimeoutExpired:
            salida.unlink(missing_ok=True)
            raise ErrorHerramienta("tiempo-agotado") from None
        except OSError:
            raise ErrorHerramienta("desconocido") from None
        if proceso.returncode == _MUERTO_POR_TAMANO:
            # Lo comprimido pesaría más que el tope de un archivo: el original pesa menos.
            salida.unlink(missing_ok=True)
            return self._original(entrada, carpeta_trabajo)
        if proceso.returncode != 0 or not salida.is_file() or not _es_pdf(salida):
            salida.unlink(missing_ok=True)
            raise ErrorHerramienta("desconocido")
        if salida.stat().st_size >= entrada.stat().st_size:
            # Comprimido no gana nada: se devuelve el original y la web lo explica.
            salida.unlink()
            return self._original(entrada, carpeta_trabajo)
        return Resultado(ruta=salida, tipo_mime="application/pdf", nombre_sugerido=NOMBRE_SALIDA)

    @staticmethod
    def _original(entrada: Path, carpeta: Path) -> Resultado:
        return Resultado(
            ruta=_devolver_original(entrada, carpeta),
            tipo_mime="application/pdf",
            nombre_sugerido=NOMBRE_ORIGINAL,
            aviso="original-devuelto",
        )
