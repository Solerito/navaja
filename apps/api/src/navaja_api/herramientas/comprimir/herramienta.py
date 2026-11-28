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

Ghostscript repara como puede los PDF rotos y podría dejarse páginas por el camino: si el
comprimido no tiene las mismas páginas que la entrada, o pikepdf no lo puede abrir, también se
devuelve el original.

`pdfwrite` reescribe el PDF entero: si la entrada tiene una firma digital, en el comprimido deja
de valer, y se avisa con `firma-invalidada`. Los PDF cifrados (también los que solo tienen
restricciones) ya los rechaza la validación común con `pdf-protegido`: saldrían sin ellas.
"""

import os
import shutil
import signal
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Literal

import pikepdf
from pydantic import BaseModel, ConfigDict

from navaja_api.herramientas.contrato import (
    Aviso,
    CodigoError,
    Entrada,
    ErrorHerramienta,
    Ficha,
    Limites,
    Resultado,
)
from navaja_api.herramientas.plazo import tiempo_restante
from navaja_api.seguridad.validacion import CABECERA_PDF, abrir_pdf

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
# Tope de nodos del árbol de campos del formulario que se meten para buscar una firma.
MAXIMO_CAMPOS = 100_000
# Bit 2 de `SigFlags` en `/AcroForm` (AppendOnly).
_APPEND_ONLY = 2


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


def tiene_firma(pdf: pikepdf.Pdf) -> bool:
    """Si el PDF tiene una firma digital que se perdería al reescribirlo.

    Cuenta como firmado: un `/Perms` en el catálogo con `/DocMDP` o `/UR3` (firma de
    certificación o de derechos de uso), el bit 2 de `SigFlags` (AppendOnly: el documento tiene
    firmas y solo admite añadir al final) o un campo de tipo `/Sig` (también heredado del campo
    padre) con valor (`/V`). El bit 1 de `SigFlags` (SignaturesExist) no basta: solo dice que hay
    un campo de firma, firmado o no (PDF 32000-1, tabla 219).
    """
    permisos = pdf.Root.get("/Perms")
    if isinstance(permisos, pikepdf.Dictionary) and any(
        clave in permisos for clave in ("/DocMDP", "/UR3")
    ):
        return True
    formulario = pdf.Root.get("/AcroForm")
    if not isinstance(formulario, pikepdf.Dictionary):
        return False
    banderas = formulario.get("/SigFlags")
    # pikepdf da los enteros como `int` y los reales como `Decimal`; `bool` no cuenta.
    if (
        isinstance(banderas, int | Decimal)
        and not isinstance(banderas, bool)
        and int(banderas) & _APPEND_ONLY
    ):
        return True
    campos = formulario.get("/Fields")
    if not isinstance(campos, pikepdf.Array):
        return False
    firma = pikepdf.Name("/Sig")
    pendientes: list[tuple[object, object]] = []
    metidos = 0

    def meter(hijos: pikepdf.Array, tipo: object) -> bool:
        """Mete los hijos en `pendientes`; `False` si con ellos se pasa de `MAXIMO_CAMPOS`."""
        nonlocal metidos
        metidos += len(hijos)
        if metidos > MAXIMO_CAMPOS:
            return False
        pendientes.extend((hijo, tipo) for hijo in hijos)
        return True

    # Iterativo, con los objetos ya vistos y un tope: un PDF puede traer ciclos en `/Kids`.
    # Si el formulario no cabe en el tope, se da por firmado: mejor un aviso de más que perder
    # una firma sin decirlo.
    if not meter(campos, None):
        return True
    vistos: set[tuple[int, int]] = set()
    while pendientes:
        campo, tipo_heredado = pendientes.pop()
        if not isinstance(campo, pikepdf.Dictionary):
            continue
        if campo.is_indirect:
            if campo.objgen in vistos:
                continue
            vistos.add(campo.objgen)
        tipo = campo.get("/FT", tipo_heredado)
        if tipo == firma and "/V" in campo:
            return True
        hijos = campo.get("/Kids")
        if isinstance(hijos, pikepdf.Array) and not meter(hijos, tipo):
            return True
    return False


def _analizar_entrada(entrada: Path) -> tuple[int, bool]:
    """Páginas de la entrada y si tiene firma. Ya ha pasado la validación común; si aun así
    no se puede leer, `desconocido`."""
    codigo: CodigoError | None = None
    paginas, firmada = 0, False
    try:
        with abrir_pdf(entrada) as pdf:
            paginas = len(pdf.pages)
            try:
                firmada = tiene_firma(pdf)
            except Exception:
                # Un formulario tan roto que no se puede recorrer no tumba la compresión: no se
                # avisa de una firma que no se ha podido ver (la página ya lo dice antes de subir).
                firmada = False
    except Exception:
        codigo = "desconocido"
    if codigo is not None:
        # Fuera del except: el mensaje de pikepdf lleva la ruta.
        raise ErrorHerramienta(codigo)
    return paginas, firmada


def _paginas_del_resultado(salida: Path) -> int | None:
    """Páginas del comprimido, o `None` si pikepdf no lo puede abrir."""
    try:
        with abrir_pdf(salida) as pdf:
            if pdf.is_encrypted:
                return None
            return len(pdf.pages)
    except Exception:
        return None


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
        paginas, firmada = _analizar_entrada(entrada)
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
        if _paginas_del_resultado(salida) != paginas:
            # Ghostscript se ha dejado (o inventado) páginas al reparar: el original es más fiel.
            salida.unlink()
            return self._original(entrada, carpeta_trabajo)
        aviso: Aviso | None = "firma-invalidada" if firmada else None
        return Resultado(
            ruta=salida, tipo_mime="application/pdf", nombre_sugerido=NOMBRE_SALIDA, aviso=aviso
        )

    @staticmethod
    def _original(entrada: Path, carpeta: Path) -> Resultado:
        return Resultado(
            ruta=_devolver_original(entrada, carpeta),
            tipo_mime="application/pdf",
            nombre_sugerido=NOMBRE_ORIGINAL,
            aviso="original-devuelto",
        )
