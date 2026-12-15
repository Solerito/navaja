"""Modo Rápido: PDF a Markdown con PyMuPDF4LLM y su análisis de maquetación (`pymupdf.layout`).

PyMuPDF4LLM 2.2 usa por defecto el modelo de maquetación que trae PyMuPDF 2.x en
`pymupdf.layout` (una red con onnxruntime; el paquete `pymupdf-layout` es solo de transición):
clasifica cada bloque de la página (título, encabezado de
sección, lista, tabla, imagen, cabecera y pie de página...) y con eso salen los títulos, las
listas y las tablas. Aquí se activa a propósito (`use_layout(True)`) y se usa sin OCR: el modo
Rápido no lee el texto de las imágenes (ver «Páginas escaneadas»).

Todo lo pesado (PyMuPDF, PyMuPDF4LLM, onnxruntime, numpy) se importa en `_cargar_motor`,
dentro de `convertir`, que solo se llama desde `ejecutar` de la herramienta: en el proceso del
trabajo, después de que este se aísle (Landlock y seccomp solo encierran al hilo que los pone y
a lo que se cree después, y el proceso debe tener un solo hilo al aislarse). Este módulo, al
importarse, solo carga la biblioteca estándar. Antes de importar se ponen a 1 los hilos de
OpenMP y OpenBLAS (numpy), y onnxruntime crea sus sesiones con un solo hilo: así no arranca
ningún hilo de más, ni reserva su pila y su memoria (cuentan para `RLIMIT_AS`).

Telemetría de onnxruntime: en Linux, onnxruntime 1.32 trae la de Microsoft (1DS). Al crear su
entorno guarda un identificador del equipo en `$HOME/Microsoft/DeveloperTools/.onnxruntime`, una
base de datos de eventos y un archivo de sesión (`.ses`), e intentaría subirlos por HTTPS (en el
trabajo no puede: no tiene sockets). Los eventos son de onnxruntime (versión, equipo, sesiones
del modelo), no del PDF, pero no deben existir: se apaga con `ORT_DISABLE_TELEMETRY=1` antes de
importarlo y con `disable_telemetry_events()`. Además, la conversión corre con el `HOME`, las
carpetas XDG y el directorio actual en una carpeta propia dentro de la del trabajo
(`CARPETA_MOTOR`), que se borra al terminar: si alguna biblioteca escribe algo, no queda.

El PDF ya ha pasado la validación común con pikepdf (cifrado, dañado, páginas). MuPDF lo vuelve
a abrir aquí, con sus avisos y errores apagados (llevan trozos del contenido), y se vuelven a
mirar el cifrado y las páginas, porque MuPDF repara a su manera y podría ver otra cosa.

Páginas giradas (`/Rotate`): PyMuPDF4LLM quita el giro antes de analizar cada página
(`remove_rotation`), conservando cómo se ve. Si el texto estaba escrito en horizontal sin girar
(por ejemplo, una página girada en un visor), tras quitar el giro queda en vertical o boca abajo,
y PyMuPDF4LLM solo lee líneas horizontales: se perdía todo. Por eso, antes de analizar, una
página girada cuyo texto es horizontal sin girar se deja sin giro (`set_rotation(0)`), y sus
imágenes se pintan después con el giro original, como se ven. Si el texto está escrito para el
giro (una tabla apaisada), se deja y PyMuPDF4LLM lo endereza.

Cabeceras y pies de página: se conservan, salvo los que repiten el texto de uno anterior (sin
contar las cifras, como «Página 3 de 10»), que solo salen la primera vez. El modelo marca a veces
como cabecera texto que no lo es (una línea suelta, el remitente de una carta), y perder
contenido es peor que repetir una cabecera.

Marcado: el texto del PDF no puede salir como Markdown o HTML activo (una imagen remota, un
`<script>`, un enlace `javascript:` o de Obsidian, un bloque `dataviewjs` o un `$=` de Dataview).
Fuera del código se escapan las barras invertidas, todos los `[` (sin ellos no hay enlaces,
imágenes ni enlaces de Obsidian), todos los acentos graves (sin ellos no hay código ni vallas) y
todos los `<` (sin ellos no hay HTML ni enlaces automáticos), salvo las etiquetas sin atributos
que genera PyMuPDF4LLM (`<br>`, `<sup>`, `<u>`, `<mark>`), y una línea que empieza por `~~~` lleva
`\\` delante. Los `>` se dejan: sin `<` no cierran nada, y PyMuPDF4LLM los usa para las notas al
pie. Solo quedan activos lo que genera la herramienta, marcado en origen con no-caracteres de
Unicode (`_MARCAS`) que antes se quitan de todo el texto del PDF:

- las líneas de imagen `![](imagenes-<id>/imagen-NNN.png)` (o `.jpg`), con rutas que están en el
  `.zip`; con `enlaces="obsidian"`, la misma línea sale como `![[imagenes-<id>/imagen-NNN.png]]`.
  Se reconocen por la línea entera que escribe PyMuPDF4LLM con una ruta propia, y el `<id>` sale
  de `secrets` en cada conversión: el texto del PDF no lo puede adivinar;
- las `|` que separan las celdas de una tabla (las de dentro de una celda van escapadas);
- los bloques de código (texto monoespaciado): su contenido va tal cual, entre vallas de acentos
  graves más largas que cualquier serie de acentos de dentro, y sin lenguaje (Dataview solo
  ejecuta los bloques `dataview` y `dataviewjs`);
- el código en línea: igual, entre delimitadores más largos que lo de dentro. Si empieza por
  `=` o `$=` (una consulta de Dataview), sale como texto normal, escapado.

Imágenes: el modelo marca las zonas de imagen (fotos, gráficos, fórmulas) y aquí se pinta cada una
a 150 ppp como mucho, con nombres propios (`imagenes-<id>/imagen-001.png`...), nunca sacados del
PDF. El `<id>` son seis caracteres `[a-z0-9]` al azar (`secrets`), nuevos en cada conversión: así
no chocan dos conversiones descomprimidas en la misma carpeta. Se guarda en JPEG (`.jpg`) solo si
ocupa menos de la mitad que en PNG, lo que pasa con las fotos; los gráficos y los dibujos, con
colores planos, se quedan en PNG. Se saltan las diminutas y las de un solo color; las repetidas
(un logotipo en cada página) se guardan una vez. Con topes de número, de píxeles por imagen y de
bytes entre todas. Con los topes llenos ya no se pinta ninguna, salvo las
que parecen repetidas de una guardada (imágenes del PDF de las mismas dimensiones y la misma zona),
que se pintan para confirmarlo. Lo que no cabe (o no se puede pintar, por ejemplo una imagen enorme
que no cabe en la memoria del trabajo) se deja fuera y el resultado lleva el aviso
`imagenes-omitidas`. Con `con_imagenes=False` (la opción `omitir`) no se pinta ninguna: el resultado
es siempre `documento.md`, sin líneas de imagen y sin aviso.

Páginas escaneadas: sin OCR, una página que es una imagen no da texto. Antes del modelo de
maquetación (que no gasta tiempo en un PDF que no puede leer) se clasifica cada página con lo que
MuPDF dice de ella (`_clasificar_paginas`), en una sola pasada por página: de un mismo análisis
del contenido (`get_textpage` con las imágenes) salen el texto y las cajas de las imágenes (sin
decodificar ninguna; un análisis de la página entera, con el mismo coste que ya tiene en el
motor, no uno barato):

- con texto: más de `MAXIMO_CARACTERES_ESCANEADA` caracteres que no sean espacio. También si el
  texto es una capa de OCR invisible (modo de dibujo 3): se lee y se convierte como cualquier otra;
- escaneada: con ese texto o menos y con imágenes que cubren al menos `FRACCION_ESCANEADA` de la
  página (cada caja recortada a la página, sin contar dos veces lo que se solapa y sin las
  imágenes dibujadas con una matriz degenerada, que se ven como una línea). Si cubren menos de
  `FRACCION_ESCANEADA_CON_SELLO`, además no pueden ser más de `MAXIMO_IMAGENES_A_MEDIAS`: un
  escaneado es una imagen, o unas pocas tiras, y una galería de fotos que llena la mitad de la
  página no es un escaneado aunque tenga poco texto;
- otra (en blanco, con poco texto y sin imágenes grandes, o que no se ha podido mirar): no cuenta
  para nada.

Sellos: los escaneados suelen llevar en cada página una línea de texto que repite el programa o
el archivo («Expediente 2023/4411 - página 3 de 40», «Escaneado con CamScanner»). La regla exacta:
las páginas cuyas imágenes cubren al menos `FRACCION_ESCANEADA_CON_SELLO` (casi toda la página,
como un escaneado de verdad) son «casi enteras»; si hay dos o más, una línea de texto que se
repite en todas ellas, sin contar mayúsculas, espacios ni cifras, no cuenta para el umbral de
caracteres de esas páginas. Las páginas que solo llegan a `FRACCION_ESCANEADA` no descuentan nada:
con más de `MAXIMO_CARACTERES_ESCANEADA` caracteres son páginas con texto, también con un pie
repetido (un álbum de fotos o unas diapositivas con «Álbum familiar 2024 - página 3» siguen dando
su Markdown). Con una sola página casi entera no hay con qué comparar el sello, y un sello largo
hace que cuente como página con texto.

Si ninguna página tiene texto y alguna es escaneada, el PDF es un escaneado: error
`pdf-escaneado` y no se escribe nada. Si hay páginas con texto y alguna escaneada, sale el
Markdown con el aviso `paginas-escaneadas` (su texto no se ha podido leer). El aviso del
resultado es uno solo: `paginas-escaneadas` gana a `imagenes-omitidas` (que no es lo que más
debe saber quien lee el resultado), y sale también con la opción `omitir` (no es algo que haya
pedido el usuario). Una foto a página completa en un documento de texto cuenta como escaneada:
es indistinguible de un escaneado por su aspecto, y el aviso es solo informativo.

Tiempo: el trabajo para antes de que lo mate el servidor (`MARGEN_TIEMPO_S`), borra lo escrito
a medias y responde `tiempo-agotado`. En POSIX, con una alarma (`SIGALRM`), que corta también a
mitad de la conversión; en todas partes, además, se mira el reloj entre imagen e imagen.
"""

from __future__ import annotations

import contextlib
import hashlib
import heapq
import math
import os
import re
import secrets
import shutil
import signal
import threading
import time
import warnings
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from navaja_api.config import MIB
from navaja_api.herramientas.contrato import Aviso, CodigoError, ErrorHerramienta, Resultado
from navaja_api.herramientas.plazo import MARGEN_S, plazo_con_margen

if TYPE_CHECKING:
    from types import ModuleType

# Nombres fijos en la carpeta del trabajo; la descarga lleva el mismo nombre.
NOMBRE_MD = "documento.md"
NOMBRE_ZIP = "documento.zip"
NOMBRE_PARCIAL = "documento.parcial"
PREFIJO_IMAGENES = "imagenes-"
"""La carpeta de las imágenes es `imagenes-<id>`, con `<id>` de `_nuevo_id`."""
_ALFABETO_ID = "abcdefghijklmnopqrstuvwxyz0123456789"
_LONGITUD_ID = 6
CARPETA_MOTOR = ".motor"
"""`HOME`, carpetas XDG y directorio actual de la conversión, dentro de la del trabajo. Se borra
al terminar, con lo que hayan escrito las bibliotecas."""

# Opciones de la herramienta (`herramienta.Opciones`), aquí para que las use la conversión sin
# importar `herramienta.py`, que importa este módulo.
Enlaces = Literal["estandar", "obsidian"]
"""Cómo se escriben los enlaces a las imágenes: `![](ruta)` o `![[ruta]]`."""
Imagenes = Literal["incluir", "omitir"]
"""Si se extraen las imágenes (`.zip`) o solo se escribe el `.md`."""

# El trabajo para este margen antes de que se acabe su tiempo (o a la mitad, si queda poco),
# para borrar lo escrito y responder `tiempo-agotado` él mismo.
MARGEN_TIEMPO_S = MARGEN_S

# Imágenes.
DPI_IMAGENES = 150
# JPEG solo si ocupa menos de esta fracción del PNG (fotos), con esta calidad.
FRACCION_JPEG = 0.5
CALIDAD_JPEG = 85
_FIRMA_JPEG = b"\xff\xd8\xff"
MINIMO_LADO_PT = 24
"""Una zona de imagen más estrecha o más baja que esto (unos 8 mm) no se extrae: iconos,
viñetas y filetes."""
MAXIMO_IMAGENES = 200
MAXIMO_PIXELES_IMAGEN = 4_000_000
"""Con más píxeles a 150 ppp (más que un A4 entero), se pinta a menos resolución."""
MAXIMO_BYTES_IMAGENES = 32 * MIB

# Texto y resultado.
MAXIMO_BYTES_MARKDOWN = 16 * MIB
MAXIMO_BYTES_RESULTADO = 50 * MIB
"""El `.zip` no pasa del tamaño máximo de la subida."""
MAXIMO_PUNTOS_PAGINA = 25_000_000
"""Área máxima de una página en puntos cuadrados (unos 1,75 m de lado; un A0 tiene 8 millones).
El modelo de maquetación pinta cada página a 72 ppp: una página mayor no cabría en la memoria
del trabajo."""

# Páginas escaneadas (ver el principio del módulo).
MAXIMO_CARACTERES_ESCANEADA = 20
"""Una página con este texto o menos (sin contar espacios) puede ser un escaneado: un número de
página o un sello suelto no le dan texto, pero un título o un pie de figura (más de una línea
corta) sí."""
MAXIMO_CARACTERES_CON_SELLOS = 200
"""Solo las páginas con este texto o menos (sin contar espacios) se miran por si su texto son
sellos repetidos: con más es texto de verdad y no hace falta ni mirar las imágenes."""
FRACCION_ESCANEADA = 0.5
"""Fracción mínima de la página que tapan las imágenes para que sea un escaneado: un escaneado
llena la página con márgenes, no siempre hasta el borde, y una figura con su pie no llega a la
mitad."""
FRACCION_ESCANEADA_CON_SELLO = 0.75
"""Fracción de la página que tapan las imágenes para descontar los sellos repetidos (ver el
principio del módulo). Un escaneado A4 con márgenes de hasta 1,5 cm cubre el 77 % (con 1 cm,
el 84 %, y sin margen, todo): sigue pasando. Una rejilla de fotos o una diapositiva con una
imagen grande y un pie, que quedan por debajo, no."""
MAXIMO_IMAGENES_A_MEDIAS = 16
"""Imágenes distintas (cajas recortadas a la página) que puede tener una página que cubren menos
de `FRACCION_ESCANEADA_CON_SELLO` y aun así ser un escaneado. Un escáner entrega una imagen por
página, o unas pocas tiras; con más, es una galería o un collage. Por encima de esa fracción no
hay tope: unas tiras que llenan la página son un escaneado, sean las que sean."""
FRACCION_MINIMA_DE_LA_CAJA = 0.1
"""Una imagen cuyo paralelogramo (el área que dice su matriz) llena menos de esta fracción de su
caja envolvente se ve como una línea (matriz degenerada), aunque su caja sea la página entera:
no cuenta. Una imagen girada 45 grados llena el 50 % de su caja, y una muy sesgada, bastante
más que esto."""
MAXIMO_CAJAS_DE_IMAGEN = 10_000
"""Cajas de imagen distintas que se unen por página (la unión cuesta unos 0,15 s con esta
cantidad). Con más (ningún PDF real las tiene, ni un mosaico de escáner), solo cuentan las de
más área: la fracción que sale nunca es mayor que la real, así que una página con miles de
imágenes solapadas no se marca como escaneada por error."""

# Clases del modelo que se guardan como imagen (como hace PyMuPDF4LLM).
_CLASES_DE_IMAGEN = frozenset({"picture", "formula"})
# Clases que `to_markdown` no escribe con `text_to_md` (el único sitio donde salen bloques de
# código); el resto, sí.
_CLASES_SIN_BLOQUES = frozenset(
    {"picture", "formula", "table", "title", "section-header", "list-item", "footnote"}
)
# Fecha fija dentro del `.zip`: la hora del servidor no dice nada a nadie.
_FECHA_ZIP = (1980, 1, 1, 0, 0, 0)
# Variables que leen OpenMP, OpenBLAS (el de numpy) y compañía al cargarse.
_VARIABLES_DE_HILOS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
)
# Variables que apuntan a la carpeta propia de la conversión (`CARPETA_MOTOR`).
_VARIABLES_DEL_MOTOR = (
    "HOME",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
)
_LINEA_EN_BLANCO = re.compile(r"\s*")
# Un `---` en la primera línea: Obsidian leería lo que sigue como propiedades (YAML).
_PROPIEDADES = re.compile(r"-{3,}[ \t]*(?:\n|$)")
# Cabeceras y pies de página.
_CLASES_DE_CABECERA = frozenset({"page-header", "page-footer"})
_CIFRAS = re.compile(r"\d+")
_ESPACIOS = re.compile(r"\s+")
_PALABRAS = re.compile(r"\S+")

# Marcas de lo que genera la herramienta, que la limpieza deja activo. Son no-caracteres de
# Unicode (U+FDD0 a U+FDD3 y U+FFFF): no son letras, pero un PDF los puede producir (su tabla
# ToUnicode puede asignar cualquier código a un glifo). Por eso se quitan de todo el texto del
# PDF antes de generar el Markdown (`_quitar_marcas`): así cualquier marca que llegue a la
# limpieza la ha puesto la herramienta. Un PDF que los use pierde esos caracteres, que no se
# verían de todas formas.
_BARRA_EN_CELDA = chr(0xFFFF)
"""Una `|` dentro de una celda de tabla: la limpieza la escribe como `\\|`."""
_BLOQUE = chr(0xFDD0)
"""Línea que abre un bloque de código."""
_FIN_BLOQUE = chr(0xFDD1)
"""Línea que cierra un bloque de código."""
_CODIGO = chr(0xFDD2)
"""Empieza el código en línea."""
_FIN_CODIGO = chr(0xFDD3)
"""Termina el código en línea."""
_MARCAS = (_BARRA_EN_CELDA, _BLOQUE, _FIN_BLOQUE, _CODIGO, _FIN_CODIGO)
_CODIGO_EN_LINEA = re.compile(f"{_CODIGO}([^{_CODIGO}{_FIN_CODIGO}]*){_FIN_CODIGO}")
_SERIE_DE_ACENTOS = re.compile(r"`+")
# Las únicas etiquetas que se dejan: las que genera PyMuPDF4LLM, sin atributos.
_ETIQUETA_PERMITIDA = re.compile(r"<(?:br|/?sup|/?u|/?mark)>")
# Marcas de PyMuPDF4LLM alrededor del texto de una imagen (comentarios HTML) y el `<br>` que
# va delante: fuera, estén donde estén en la línea.
_MARCAS_DE_TEXTO_EN_IMAGEN = re.compile(
    r"(?:<br>)?<!-- (?:Start|End) of picture text -->", re.IGNORECASE
)
# Una línea que, con hasta 3 espacios delante, abriría un bloque de código con tildes.
_VALLA_DE_TILDES = re.compile(r"( {0,3})(~~~)")
# Prefijos de las consultas en línea de Dataview (`= ...` y `$= ...`).
_PREFIJOS_DATAVIEW = ("=", "$=")


class _TiempoAgotado(BaseException):
    """Se acaba el tiempo. De `BaseException`, para que ningún `except Exception` de las
    bibliotecas se la trague."""


class _Nulo:
    """Salida que lo tira todo: mensajes de PyMuPDF y `print` de PyMuPDF4LLM."""

    def write(self, texto: str) -> int:
        return len(texto)

    def flush(self) -> None:
        pass


@contextlib.contextmanager
def _silencio() -> Iterator[None]:
    """Ni `print` ni avisos de Python mientras se convierte: pueden llevar trozos del texto.

    En el proceso del trabajo la salida ya va a /dev/null; esto cubre la herramienta llamada
    desde otro sitio (las pruebas)."""
    nulo = _Nulo()
    with (
        warnings.catch_warnings(),
        contextlib.redirect_stdout(nulo),  # type: ignore[type-var]
        contextlib.redirect_stderr(nulo),  # type: ignore[type-var]
    ):
        warnings.simplefilter("ignore")
        yield


@contextlib.contextmanager
def _carpeta_del_motor(carpeta: Path) -> Iterator[None]:
    """Mientras dura, `HOME`, las carpetas XDG y el directorio actual son `CARPETA_MOTOR`
    dentro de `carpeta`; al salir se restauran y la carpeta se borra con lo que tenga."""
    propia = carpeta / CARPETA_MOTOR
    propia.mkdir(mode=0o700, exist_ok=True)
    anteriores = {nombre: os.environ.get(nombre) for nombre in _VARIABLES_DEL_MOTOR}
    directorio = os.getcwd()
    try:
        for nombre in _VARIABLES_DEL_MOTOR:
            os.environ[nombre] = str(propia)
        os.chdir(propia)
        yield
    finally:
        os.chdir(directorio)
        for nombre, valor in anteriores.items():
            if valor is None:
                os.environ.pop(nombre, None)
            else:
                os.environ[nombre] = valor
        shutil.rmtree(propia, ignore_errors=True)


def _plazo_s() -> float:
    """Segundos que tiene la conversión: lo que le queda al trabajo menos el margen (o la
    mitad, si queda poco)."""
    return plazo_con_margen(MARGEN_TIEMPO_S)


def _al_sonar(_senal: int, _marco: object) -> None:
    raise _TiempoAgotado


class _Alarma:
    """Lanza `_TiempoAgotado` al pasar el plazo, aunque la conversión esté a medias.

    Solo en POSIX y en el hilo principal (donde Python atiende las señales): el proceso del
    trabajo ejecuta ahí la herramienta. En otro caso no hace nada y valen las comprobaciones
    del reloj entre imágenes. Python atiende la señal entre instrucciones: una llamada larga a
    MuPDF o a onnxruntime (una página) termina antes."""

    def __init__(self) -> None:
        self._anterior: Any = None
        self._armada = False

    def armar(self, segundos: float) -> None:
        if (
            not hasattr(signal, "setitimer")
            or threading.current_thread() is not threading.main_thread()
        ):
            return
        self._anterior = signal.signal(signal.SIGALRM, _al_sonar)
        self._armada = True
        # Vuelve a sonar cada segundo: si una biblioteca se tragara la primera, no las demás.
        signal.setitimer(signal.ITIMER_REAL, segundos, 1.0)

    def desarmar(self) -> None:
        """Para el temporizador y deja el manejador de antes. Si suena justo ahora (antes de
        pararlo, o una señal ya pendiente), lo vuelve a intentar: nunca queda armada ni sale
        de aquí un `_TiempoAgotado`."""
        while self._armada:
            try:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, self._anterior)
                self._armada = False
            except _TiempoAgotado:
                continue


@contextlib.contextmanager
def _alarma(segundos: float) -> Iterator[None]:
    """`_Alarma` armada mientras dura el bloque."""
    alarma = _Alarma()
    alarma.armar(segundos)
    try:
        yield
    finally:
        alarma.desarmar()


def _comprobar_reloj(fin: float) -> None:
    if time.monotonic() >= fin:
        raise _TiempoAgotado


def _quitar_marcas(texto: str) -> str:
    for marca in _MARCAS:
        texto = texto.replace(marca, "")
    return texto


def _sesiones_de_un_hilo(ort: ModuleType) -> None:
    """Hace que toda sesión de onnxruntime use un solo hilo y solo la CPU.

    `pymupdf.layout` crea sus sesiones sin decir cuántos hilos (onnxruntime usaría uno por
    núcleo) ni admite que se le pase: se cambia la clase en el módulo, antes de que las cree.
    Solo afecta a este proceso."""
    base = ort.InferenceSession
    if getattr(base, "_navaja_un_hilo", False):
        return

    class SesionDeUnHilo(base):  # type: ignore[misc, valid-type]
        _navaja_un_hilo = True

        def __init__(
            self,
            ruta: object,
            sess_options: Any = None,
            providers: object = None,
            provider_options: object = None,
            **kwargs: object,
        ) -> None:
            opciones = sess_options if sess_options is not None else ort.SessionOptions()
            opciones.intra_op_num_threads = 1
            opciones.inter_op_num_threads = 1
            opciones.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            opciones.log_severity_level = 4
            opciones.add_session_config_entry("session.intra_op.allow_spinning", "0")
            opciones.add_session_config_entry("session.inter_op.allow_spinning", "0")
            super().__init__(
                ruta, sess_options=opciones, providers=["CPUExecutionProvider"], **kwargs
            )

    ort.InferenceSession = SesionDeUnHilo


def _barras_escapadas_en_tablas(utils: ModuleType) -> None:
    """Hace que una `|` dentro de una celda no parta la fila de la tabla.

    PyMuPDF4LLM escribe cada celda tal cual entre `|` (`utils.table_to_markdown`), durante el
    análisis. Se cambia por una función que quita las marcas del texto de las celdas y marca sus
    barras con `_BARRA_EN_CELDA`; la limpieza las escribe como `\\|`. Solo afecta a este
    proceso."""
    original = utils.table_to_markdown
    if getattr(original, "_navaja_barras", False):
        return

    def tabla_con_barras_marcadas(celdas: list[list[str | None]]) -> str:
        return original(
            [
                [
                    None if celda is None else _quitar_marcas(celda).replace("|", _BARRA_EN_CELDA)
                    for celda in fila
                ]
                for fila in celdas
            ]
        )

    tabla_con_barras_marcadas._navaja_barras = True  # type: ignore[attr-defined]
    utils.table_to_markdown = tabla_con_barras_marcadas


def _bloques_de_codigo_marcados(document_layout: ModuleType) -> None:
    """Hace que un bloque de código salga entre las líneas `_BLOQUE` y `_FIN_BLOQUE`, con su
    contenido tal cual; la limpieza pone las vallas. Solo afecta a este proceso."""
    original = document_layout.code_block_to_md
    if getattr(original, "_navaja_bloques", False):
        return

    def bloque_marcado(textlines: list[dict[str, Any]]) -> str:
        lineas = document_layout.code_block_lines(textlines)
        return "".join([f"{_BLOQUE}\n", *(f"{linea}\n" for linea in lineas), f"{_FIN_BLOQUE}\n\n"])

    bloque_marcado._navaja_bloques = True  # type: ignore[attr-defined]
    document_layout.code_block_to_md = bloque_marcado


def _cargar_motor() -> tuple[ModuleType, ModuleType]:
    """Importa y prepara PyMuPDF y PyMuPDF4LLM con la maquetación. Devuelve `(pymupdf,
    document_layout)`.

    Solo aquí se importan: dentro del proceso del trabajo, ya aislado."""
    for nombre in _VARIABLES_DE_HILOS:
        os.environ[nombre] = "1"
    # Sin la telemetría de onnxruntime (ver el principio del módulo): antes de cargarlo.
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    # onnxruntime carga numpy (y con él OpenBLAS): después de las variables.
    import onnxruntime

    apagar_telemetria = getattr(onnxruntime, "disable_telemetry_events", None)
    if callable(apagar_telemetria):
        apagar_telemetria()
    _sesiones_de_un_hilo(onnxruntime)
    onnxruntime.set_default_logger_severity(4)

    import pymupdf

    nulo = _Nulo()
    pymupdf.set_messages(stream=nulo)
    pymupdf.set_log(stream=nulo)
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)

    import pymupdf4llm
    from pymupdf4llm.helpers import document_layout, utils

    _barras_escapadas_en_tablas(utils)
    _bloques_de_codigo_marcados(document_layout)
    pymupdf4llm.use_layout(True)
    # Crea el modelo (y sus sesiones de un hilo) aquí, no a mitad de la primera página.
    import pymupdf.layout  # noqa: F401

    onnxruntime.set_default_logger_severity(4)
    return pymupdf, document_layout


def _abrir(pymupdf: ModuleType, entrada: Path) -> Any:
    """El documento abierto con MuPDF, o `pdf-danado`. El mensaje de la excepción lleva la
    ruta: se convierte en código fuera del `except`."""
    documento = None
    try:
        documento = pymupdf.open(str(entrada), filetype="pdf")
    except Exception:
        documento = None
    if documento is None:
        raise ErrorHerramienta("pdf-danado")
    return documento


def _comprobar_documento(documento: Any, paginas_maximas: int) -> None:
    """Lo que la validación común ya miró con qpdf, otra vez con lo que ve MuPDF, y el tamaño
    de las páginas.

    Si MuPDF no puede contar o cargar las páginas (por ejemplo, un `/Count` que no coincide con
    las páginas que hay, que qpdf repara contando los hijos), es un PDF dañado."""
    codigo: CodigoError | None = None
    try:
        if documento.needs_pass or documento.is_encrypted:
            codigo = "pdf-protegido"
        elif not documento.is_pdf:
            codigo = "pdf-danado"
        elif documento.page_count < 1:
            codigo = "sin-paginas"
        elif documento.page_count > paginas_maximas:
            codigo = "demasiadas-paginas"
        else:
            for numero in range(documento.page_count):
                rect = documento.load_page(numero).rect
                if rect.width * rect.height > MAXIMO_PUNTOS_PAGINA:
                    codigo = "desconocido"
                    break
    except Exception:
        # El mensaje puede llevar trozos del PDF: se convierte en código fuera del `except`.
        codigo = "pdf-danado"
    if codigo is not None:
        raise ErrorHerramienta(codigo)


def _clave_de_texto(texto: str) -> str:
    """El texto sin mayúsculas, espacios repetidos ni cifras (todas valen «0»): así «Página 3 de
    10» y «Página 4 de 10» son la misma línea."""
    return _ESPACIOS.sub(" ", _CIFRAS.sub("0", texto)).strip().lower()


def _area_unida(cajas: list[tuple[float, float, float, float]], parar_en: float) -> float:
    """Área de la unión de las cajas (`x0, y0, x1, y1`, con área positiva), sin contar dos veces
    lo que se solapa, o lo que lleve de ella al llegar a `parar_en` (basta para saber que se
    llega).

    Barrido en x con un árbol de segmentos sobre las coordenadas y comprimidas: `n log n`, sin
    cuadrícula. Las cajas muy pequeñas o muy repetidas no encarecen nada."""
    ys = sorted({y for caja in cajas for y in (caja[1], caja[3])})
    posicion = {y: indice for indice, y in enumerate(ys)}
    huecos = len(ys) - 1
    cuenta = [0] * (4 * huecos)
    cubierto = [0.0] * (4 * huecos)
    eventos = []
    for x0, y0, x1, y1 in cajas:
        eventos.append((x0, 1, posicion[y0], posicion[y1]))
        eventos.append((x1, -1, posicion[y0], posicion[y1]))
    eventos.sort()

    def actualizar(
        nodo: int, izquierda: int, derecha: int, desde: int, hasta: int, delta: int
    ) -> None:
        if hasta <= izquierda or derecha <= desde:
            return
        if desde <= izquierda and derecha <= hasta:
            cuenta[nodo] += delta
        else:
            medio = (izquierda + derecha) // 2
            actualizar(2 * nodo, izquierda, medio, desde, hasta, delta)
            actualizar(2 * nodo + 1, medio, derecha, desde, hasta, delta)
        if cuenta[nodo] > 0:
            cubierto[nodo] = ys[derecha] - ys[izquierda]
        elif derecha - izquierda == 1:
            cubierto[nodo] = 0.0
        else:
            cubierto[nodo] = cubierto[2 * nodo] + cubierto[2 * nodo + 1]

    area = 0.0
    x_anterior = eventos[0][0]
    for x, delta, desde, hasta in eventos:
        area += cubierto[1] * (x - x_anterior)
        if area >= parar_en:
            break
        x_anterior = x
        actualizar(1, 0, huecos, desde, hasta, delta)
    return area


def _imagenes_tapan_la_pagina(
    pagina: Any,
    imagenes: list[dict[str, Any]],
    fraccion: float = FRACCION_ESCANEADA,
    maximo_cajas: int | None = None,
) -> bool:
    """Si las imágenes (`extractIMGINFO` de la página) cubren al menos `fraccion` de ella y, si
    se da `maximo_cajas`, no son más (cajas distintas) que ese número.

    Las cajas (y el texto) van en el espacio de la página sin girar, por eso se recorta contra ese
    (`derotation_matrix`). No cuentan las cajas fuera de la página, vacías o con números
    imposibles (negativos, infinitos, NaN) ni las de una imagen dibujada con una matriz
    degenerada. Si la suma de las áreas no llega, no hace falta más; si llega, la unión exacta
    (`_area_unida`). No se pinta ni se decodifica nada."""
    izquierda, arriba, derecha, abajo = pagina.rect * pagina.derotation_matrix
    minimo = fraccion * (derecha - izquierda) * (abajo - arriba)
    if not math.isfinite(minimo) or minimo <= 0:
        return False
    cajas: set[tuple[float, float, float, float]] = set()
    for imagen in imagenes:
        x0, y0, x1, y1 = (float(valor) for valor in imagen["bbox"])
        if not all(math.isfinite(valor) for valor in (x0, y0, x1, y1)):
            continue
        matriz = imagen.get("transform")
        if matriz:
            determinante = abs(matriz[0] * matriz[3] - matriz[1] * matriz[2])
            if not determinante >= FRACCION_MINIMA_DE_LA_CAJA * (x1 - x0) * (y1 - y0):
                continue
        x0, y0, x1, y1 = max(x0, izquierda), max(y0, arriba), min(x1, derecha), min(y1, abajo)
        if x1 > x0 and y1 > y0:
            cajas.add((x0, y0, x1, y1))
    if maximo_cajas is not None and len(cajas) > maximo_cajas:
        return False
    if len(cajas) > MAXIMO_CAJAS_DE_IMAGEN:
        cajas = set(heapq.nlargest(MAXIMO_CAJAS_DE_IMAGEN, cajas, key=_area_de_caja))
    suma = sum(_area_de_caja(caja) for caja in cajas)
    return suma >= minimo and _area_unida(list(cajas), minimo) >= minimo


def _area_de_caja(caja: tuple[float, float, float, float]) -> float:
    return (caja[2] - caja[0]) * (caja[3] - caja[1])


def _caracteres(texto: str, tope: int) -> int:
    """Caracteres que no son espacio del texto, parando en cuanto pasan de `tope` (devuelve
    algo mayor que `tope`, no la cuenta exacta)."""
    cuenta = 0
    for palabra in _PALABRAS.finditer(texto):
        cuenta += len(palabra.group())
        if cuenta > tope:
            break
    return cuenta


def _lineas_con_caracteres(texto: str) -> list[tuple[str, int]]:
    """Cada línea con texto como `(clave de `_clave_de_texto`, caracteres sin espacios)`."""
    lineas = []
    for linea in texto.splitlines():
        caracteres = sum(len(palabra) for palabra in linea.split())
        if caracteres:
            lineas.append((_clave_de_texto(linea), caracteres))
    return lineas


def _clasificar_paginas(documento: Any, fin: float) -> tuple[int, int]:
    """Cuántas páginas tienen texto y cuántas son escaneadas (ver el principio del módulo).

    Una sola pasada por página. Las páginas cubiertas por imágenes y con poco texto se dejan
    para el final: en las casi enteras (`FRACCION_ESCANEADA_CON_SELLO`), si son dos o más, las
    líneas que se repiten en todas son sellos y no cuentan; en las demás cuenta todo el texto.
    Si algo falla al mirar una página (el mensaje podría llevar trozos del PDF, no se usa), no
    cuenta como nada: ni tapa el aviso o el error de las demás ni se rechaza el PDF por ella."""
    import pymupdf

    opciones = pymupdf.TEXTFLAGS_TEXT | pymupdf.TEXT_PRESERVE_IMAGES
    con_texto = 0
    cubiertas: list[tuple[list[tuple[str, int]], bool]] = []
    for numero in range(documento.page_count):
        _comprobar_reloj(fin)
        try:
            pagina = documento.load_page(numero)
            analisis = pagina.get_textpage(flags=opciones)
            texto = analisis.extractTEXT()
            caracteres = _caracteres(texto, MAXIMO_CARACTERES_CON_SELLOS)
            if caracteres > MAXIMO_CARACTERES_CON_SELLOS:
                con_texto += 1
            else:
                imagenes = analisis.extractIMGINFO()
                casi_entera = _imagenes_tapan_la_pagina(
                    pagina, imagenes, FRACCION_ESCANEADA_CON_SELLO
                )
                if casi_entera or _imagenes_tapan_la_pagina(
                    pagina, imagenes, maximo_cajas=MAXIMO_IMAGENES_A_MEDIAS
                ):
                    cubiertas.append((_lineas_con_caracteres(texto), casi_entera))
                elif caracteres > MAXIMO_CARACTERES_ESCANEADA:
                    con_texto += 1
        except Exception:
            continue
    casi_enteras = [{clave for clave, _ in lineas} for lineas, casi in cubiertas if casi]
    comunes: set[str] = set.intersection(*casi_enteras) if len(casi_enteras) > 1 else set()
    escaneadas = 0
    for lineas, casi_entera in cubiertas:
        propios = sum(
            caracteres for clave, caracteres in lineas if not (casi_entera and clave in comunes)
        )
        if propios > MAXIMO_CARACTERES_ESCANEADA:
            con_texto += 1
        else:
            escaneadas += 1
    return con_texto, escaneadas


def _texto_horizontal(pagina: Any) -> bool:
    """Si la mayor parte del texto de la página va en horizontal sin contar su giro."""
    horizontal = otro = 0
    # Sin `flags`: sin imágenes, que habría que descomprimir.
    for bloque in pagina.get_text("dict", flags=0)["blocks"]:
        for linea in bloque.get("lines", ()):
            letras = sum(len(tramo["text"].strip()) for tramo in linea["spans"])
            if linea["dir"][0] > 0.9:
                horizontal += letras
            else:
                otro += letras
    return horizontal > otro


def _enderezar_paginas(documento: Any) -> dict[int, int]:
    """Quita el giro de las páginas giradas cuyo texto es horizontal sin girar (ver el
    principio del módulo). Devuelve el giro que tenía cada una, para pintar sus imágenes como se
    ven."""
    giros: dict[int, int] = {}
    for numero in range(documento.page_count):
        pagina = documento.load_page(numero)
        giro = pagina.rotation
        if giro and _texto_horizontal(pagina):
            pagina.set_rotation(0)
            giros[numero] = giro
    return giros


def _preparar_texto(pymupdf: ModuleType, document_layout: ModuleType, analizado: Any) -> None:
    """Quita las marcas (`_MARCAS`) de todo el texto del PDF y marca el código en línea.

    Un tramo monoespaciado fuera de un bloque de código sale entre `_CODIGO` y `_FIN_CODIGO` y
    sin la marca de monoespaciado (que haría que PyMuPDF4LLM pusiera sus acentos). En las cajas
    que serán bloques de código (las mismas que elige `text_to_md`) se deja tal cual."""
    monoespaciado = pymupdf.TEXT_FONT_MONOSPACED
    for pagina in analizado.pages:
        for caja in pagina.boxes:
            lineas = caja.textlines or []
            if not lineas:
                continue
            marcar = caja.boxclass not in _CLASES_DE_IMAGEN and not (
                caja.boxclass not in _CLASES_SIN_BLOQUES
                and not document_layout.is_superscripted(lineas[0])
                and document_layout.is_monospaced(lineas)
            )
            for linea in lineas:
                for tramo in linea["spans"]:
                    texto = _quitar_marcas(tramo.get("text", ""))
                    if marcar and tramo.get("flags", 0) & monoespaciado and texto.strip():
                        texto = f"{_CODIGO}{texto.strip()}{_FIN_CODIGO}"
                        tramo["flags"] &= ~monoespaciado
                    tramo["text"] = texto


def _texto_de_caja(caja: Any) -> str:
    return " ".join(
        tramo.get("text", "") for linea in caja.textlines or () for tramo in linea["spans"]
    )


def _quitar_cabeceras_repetidas(analizado: Any) -> None:
    """Deja cada cabecera o pie de página la primera vez que sale y quita las siguientes con el
    mismo texto (sin distinguir mayúsculas, espacios ni cifras).

    Al no contar las cifras, también iguala textos que solo cambian en ellas: «Capítulo 1» y
    «Capítulo 2» como cabecera son la misma, y la segunda no sale. Es el precio de quitar los
    números de página («Página 3 de 10»); el título del capítulo suele estar además en el
    cuerpo.

    Es una decisión, no un descuido: la cabecera y el pie salen una vez, y «Página 1 de 3» queda
    en mitad del texto (al final de la primera página) porque así se pierde menos contenido que
    si se quitaran todos, con un modelo que a veces llama cabecera a lo que no lo es."""
    vistas: set[str] = set()
    for pagina in analizado.pages:
        quedan = []
        for caja in pagina.boxes:
            if caja.boxclass in _CLASES_DE_CABECERA:
                clave = _clave_de_texto(_texto_de_caja(caja))
                if clave in vistas:
                    continue
                if clave:
                    vistas.add(clave)
            quedan.append(caja)
        pagina.boxes = quedan


def _nuevo_id() -> str:
    """Seis caracteres `[a-z0-9]` al azar, de `secrets` (en Linux, la llamada `getrandom`, que el
    filtro de seccomp del trabajo no prohíbe). Nunca salen del PDF."""
    return "".join(secrets.choice(_ALFABETO_ID) for _ in range(_LONGITUD_ID))


def carpeta_de_imagenes() -> str:
    """Nombre nuevo de la carpeta de las imágenes: `imagenes-<id>`."""
    return f"{PREFIJO_IMAGENES}{_nuevo_id()}"


class _Imagenes:
    """Las imágenes extraídas, escritas según salen en el `.zip` a medias (`parcial`), que solo
    se crea con la primera, dentro de la carpeta `carpeta` del `.zip`."""

    def __init__(self, parcial: Path, carpeta: str) -> None:
        self.parcial = parcial
        self.carpeta = carpeta
        self.zip: zipfile.ZipFile | None = None
        self.cantidad = 0
        self.bytes = 0
        self.omitidas = False
        self.rutas: set[str] = set()
        self._por_huella: dict[bytes, str] = {}
        self._claves: set[object] = set()

    def llena(self) -> bool:
        """Si ya no cabe ninguna imagen nueva."""
        return self.cantidad >= MAXIMO_IMAGENES or self.bytes >= MAXIMO_BYTES_IMAGENES

    def parece_guardada(self, clave: object) -> bool:
        """Si una zona con esta clave (`_clave_de_zona`) ya se ha guardado: puede ser la misma
        imagen, que no cuenta para los topes."""
        return clave is not None and clave in self._claves

    def anadir(self, datos: bytes, clave: object = None) -> str | None:
        """Guarda la imagen (PNG o JPEG, de `_pintar`) y devuelve su ruta relativa, o `None`
        si no cabe en los topes."""
        huella = hashlib.sha256(datos).digest()
        ruta = self._por_huella.get(huella)
        if ruta is None:
            if self.llena() or self.bytes + len(datos) > MAXIMO_BYTES_IMAGENES:
                self.omitidas = True
                return None
            if self.zip is None:
                self.zip = zipfile.ZipFile(self.parcial, "w")
            self.cantidad += 1
            extension = "jpg" if datos.startswith(_FIRMA_JPEG) else "png"
            ruta = f"{self.carpeta}/imagen-{self.cantidad:03d}.{extension}"
            # PNG y JPEG ya van comprimidos: se guardan tal cual.
            self.zip.writestr(_entrada_zip(ruta), datos, compress_type=zipfile.ZIP_STORED)
            self.bytes += len(datos)
            self._por_huella[huella] = ruta
            self.rutas.add(ruta)
        if clave is not None:
            self._claves.add(clave)
        return ruta

    def cerrar(self) -> None:
        if self.zip is not None:
            self.zip.close()


def _entrada_zip(nombre: str) -> zipfile.ZipInfo:
    entrada = zipfile.ZipInfo(nombre, date_time=_FECHA_ZIP)
    entrada.external_attr = 0o644 << 16
    return entrada


def _de_un_color(muestras: bytes, componentes: int) -> bool:
    if not muestras:
        return True
    primero = muestras[:componentes]
    return primero * (len(muestras) // componentes) == muestras


def _pintar(pymupdf: ModuleType, pagina: Any, zona: Any, giro: int = 0) -> bytes | None:
    """La zona de la página en PNG, o en JPEG si ocupa menos de `FRACCION_JPEG` del PNG (una
    foto), a `DPI_IMAGENES` como mucho y sin pasar de `MAXIMO_PIXELES_IMAGEN`, girada `giro`
    grados (como se ve la página); `None` si sale de un solo color (nada que ver)."""
    escala = DPI_IMAGENES / 72
    pixeles = zona.width * zona.height * escala**2
    if pixeles > MAXIMO_PIXELES_IMAGEN:
        escala *= math.sqrt(MAXIMO_PIXELES_IMAGEN / pixeles)
    # Con una matriz y no con `dpi`, que solo admite enteros.
    matriz = pymupdf.Matrix(escala, escala).prerotate(giro)
    imagen = pagina.get_pixmap(matrix=matriz, clip=zona, alpha=False, colorspace=pymupdf.csRGB)
    if imagen.width < 1 or imagen.height < 1 or _de_un_color(imagen.samples, imagen.n):
        return None
    png = imagen.tobytes("png")
    jpeg = imagen.tobytes("jpg", jpg_quality=CALIDAD_JPEG)
    return jpeg if len(jpeg) < len(png) * FRACCION_JPEG else png


def _clave_de_zona(zona: Any, imagenes_de_pagina: list[dict[str, Any]]) -> object:
    """El tamaño de la zona y las dimensiones (ancho, alto, componentes de color y bits por
    componente) de las imágenes del PDF que caen en ella, o `None` si no tiene ninguna (un
    dibujo: no se puede saber si es igual a otro sin pintarlo). Es una pista barata: si dos
    zonas la comparten, se pinta la segunda y la huella de lo guardado dice si es la misma."""
    dimensiones = tuple(
        sorted(
            (
                int(imagen.get("width") or 0),
                int(imagen.get("height") or 0),
                int(imagen.get("colorspace") or 0),
                int(imagen.get("bpc") or 0),
            )
            for imagen in imagenes_de_pagina
            if zona.intersects(imagen["bbox"])
        )
    )
    if not dimensiones:
        return None
    return (round(zona.width), round(zona.height), dimensiones)


def _extraer_imagenes(
    pymupdf: ModuleType,
    documento: Any,
    analizado: Any,
    imagenes: _Imagenes,
    fin: float,
    giros: dict[int, int],
) -> None:
    """Pinta cada zona de imagen que merezca la pena y le pone su ruta (`caja.image`), que
    `to_markdown` escribe como `![](ruta)`. Las que no se guardan quedan sin ruta."""
    for pagina_analizada in analizado.pages:
        numero = pagina_analizada.page_number - 1
        pagina = None
        imagenes_de_pagina: list[dict[str, Any]] | None = None
        for caja in pagina_analizada.boxes:
            if caja.boxclass not in _CLASES_DE_IMAGEN:
                continue
            caja.image = None
            if caja.x1 - caja.x0 < MINIMO_LADO_PT or caja.y1 - caja.y0 < MINIMO_LADO_PT:
                continue
            _comprobar_reloj(fin)
            if pagina is None:
                pagina = documento.load_page(numero)
            zona = pymupdf.Rect(caja.x0, caja.y0, caja.x1, caja.y1) & pagina.rect
            if zona.width < MINIMO_LADO_PT or zona.height < MINIMO_LADO_PT:
                continue
            clave = None
            try:
                if imagenes_de_pagina is None:
                    # Sin argumentos: solo lee las cabeceras de las imágenes, sin descomprimir
                    # ninguna. Con `hashes` o `xrefs`, PyMuPDF las descomprime todas (una
                    # página escaneada pasa de milésimas a casi medio segundo).
                    imagenes_de_pagina = pagina.get_image_info()
                clave = _clave_de_zona(zona, imagenes_de_pagina)
            except Exception:
                imagenes_de_pagina = []
            if imagenes.llena() and not imagenes.parece_guardada(clave):
                # Con los topes llenos no se pinta: no se guardaría.
                imagenes.omitidas = True
                continue
            try:
                png = _pintar(pymupdf, pagina, zona, giros.get(numero, 0))
            except Exception:
                # Una imagen que no se puede pintar (enorme, rota o sin memoria) se deja fuera.
                imagenes.omitidas = True
                continue
            if png is not None:
                caja.image = imagenes.anadir(png, clave)


def _escapar(texto: str) -> str:
    """Texto del PDF sin Markdown ni HTML activos (ver el principio del módulo)."""
    texto = texto.replace("\\", "\\\\").replace("[", "\\[").replace("`", "\\`")
    trozos = []
    ultimo = 0
    for etiqueta in _ETIQUETA_PERMITIDA.finditer(texto):
        trozos.append(texto[ultimo : etiqueta.start()].replace("<", "&lt;"))
        trozos.append(etiqueta.group())
        ultimo = etiqueta.end()
    trozos.append(texto[ultimo:].replace("<", "&lt;"))
    escapado = "".join(trozos).replace(_BARRA_EN_CELDA, "\\|")
    # Las marcas que queden sueltas (un código en línea sin cerrar) no salen.
    return _quitar_marcas(escapado)


def _serie_mas_larga(texto: str) -> int:
    return max((len(serie) for serie in _SERIE_DE_ACENTOS.findall(texto)), default=0)


def _codigo_en_linea(contenido: str) -> str:
    """Código en línea con el contenido tal cual, entre delimitadores más largos que cualquier
    serie de acentos de dentro. Una consulta de Dataview sale como texto escapado."""
    if contenido.lstrip().startswith(_PREFIJOS_DATAVIEW):
        return _escapar(contenido)
    delimitador = "`" * (_serie_mas_larga(contenido) + 1)
    # CommonMark quita un espacio a cada lado si los hay en los dos: así un acento al
    # principio o al final no se junta con el delimitador.
    relleno = " " if contenido.startswith("`") or contenido.endswith("`") else ""
    return f"{delimitador}{relleno}{contenido}{relleno}{delimitador}"


def _neutralizar(linea: str) -> str:
    """Una línea que no es de bloque de código ni una línea de imagen propia: el texto
    escapado y el código en línea marcado, activo."""
    trozos = []
    ultimo = 0
    for codigo in _CODIGO_EN_LINEA.finditer(linea):
        trozos.append(_escapar(linea[ultimo : codigo.start()]))
        trozos.append(_codigo_en_linea(codigo.group(1)))
        ultimo = codigo.end()
    trozos.append(_escapar(linea[ultimo:]))
    neutralizada = "".join(trozos)
    valla = _VALLA_DE_TILDES.match(neutralizada)
    if valla:
        neutralizada = f"{valla.group(1)}\\{neutralizada[valla.end(1) :]}"
    return neutralizada


def _valla(lineas: list[str]) -> str:
    """Valla de un bloque de código: más larga que cualquier serie de acentos de dentro, para
    que el texto del PDF no la pueda cerrar."""
    return "`" * max(3, max((_serie_mas_larga(linea) for linea in lineas), default=0) + 1)


def _enlace_de_imagen(ruta: str, enlaces: Enlaces) -> str:
    return f"![[{ruta}]]" if enlaces == "obsidian" else f"![]({ruta})"


def _limpiar_markdown(
    texto: str, rutas_de_imagenes: Iterable[str] = (), enlaces: Enlaces = "estandar"
) -> bytes:
    """Neutraliza el marcado que venga del PDF, deja como mucho una línea en blanco seguida
    (fuera de los bloques de código) y termina con un salto de línea. Nunca vacío: la web no
    acepta un resultado de 0 bytes.

    Solo quedan activos lo que genera la herramienta: las líneas de imagen (`![](ruta)`, tal
    como la escribe PyMuPDF4LLM, con una ruta de `rutas_de_imagenes`; con `enlaces="obsidian"`
    sale como `![[ruta]]`), los bloques de código, el código en línea y las barras de las
    tablas (ver el principio del módulo). Cualquier otra línea, también un `![[...]]` del PDF,
    sale escapada."""
    nuestras = {f"![]({ruta})": _enlace_de_imagen(ruta, enlaces) for ruta in rutas_de_imagenes}
    lineas = texto.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    salida: list[str] = []
    en_blanco = 0
    indice = 0
    while indice < len(lineas):
        linea = lineas[indice]
        indice += 1
        if linea == _BLOQUE:
            contenido = []
            while indice < len(lineas) and lineas[indice] != _FIN_BLOQUE:
                contenido.append(lineas[indice])
                indice += 1
            indice += 1  # La línea `_FIN_BLOQUE`.
            valla = _valla(contenido)
            salida += [valla, *contenido, valla]
            en_blanco = 0
            continue
        linea = _MARCAS_DE_TEXTO_EN_IMAGEN.sub("", linea)
        propia = nuestras.get(linea)
        linea = _neutralizar(linea) if propia is None else propia
        if _LINEA_EN_BLANCO.fullmatch(linea):
            en_blanco += 1
            if en_blanco > 1:
                continue
            linea = ""
        else:
            en_blanco = 0
        salida.append(linea)
    limpio = "\n".join(salida).strip("\n")
    if _PROPIEDADES.match(limpio):
        limpio = "\\" + limpio
    return (limpio + "\n").encode("utf-8", errors="replace")


def _convertir(
    entrada: Path,
    carpeta: Path,
    paginas_maximas: int,
    fin: float,
    enlaces: Enlaces,
    con_imagenes: bool,
) -> Resultado:
    imagenes = _Imagenes(carpeta / NOMBRE_PARCIAL, carpeta_de_imagenes())
    try:
        with _carpeta_del_motor(carpeta):
            return _convertir_y_guardar(
                entrada, carpeta, paginas_maximas, fin, imagenes, enlaces, con_imagenes
            )
    finally:
        # Si falla a medias, el `.zip` se cierra antes de borrarlo (en Windows, abierto no se
        # puede borrar). Cerrarlo dos veces no hace nada. Un fallo al cerrar no tapa el código
        # del fallo de verdad (por ejemplo, `tiempo-agotado`).
        with contextlib.suppress(Exception):
            imagenes.cerrar()


def _sin_imagenes(analizado: Any) -> None:
    """Deja sin ruta todas las zonas de imagen, sin pintar ninguna (opción `omitir`)."""
    for pagina in analizado.pages:
        for caja in pagina.boxes:
            if caja.boxclass in _CLASES_DE_IMAGEN:
                caja.image = None


def _convertir_y_guardar(
    entrada: Path,
    carpeta: Path,
    paginas_maximas: int,
    fin: float,
    imagenes: _Imagenes,
    enlaces: Enlaces,
    con_imagenes: bool,
) -> Resultado:
    pymupdf, document_layout = _cargar_motor()
    parcial = imagenes.parcial
    documento = _abrir(pymupdf, entrada)
    try:
        _comprobar_documento(documento, paginas_maximas)
        con_texto, escaneadas = _clasificar_paginas(documento, fin)
        if escaneadas and not con_texto:
            raise ErrorHerramienta("pdf-escaneado")
        giros = _enderezar_paginas(documento)
        analizado = document_layout.parse_document(
            documento,
            use_ocr=False,
            force_text=True,
            embed_images=False,
            write_images=False,
            show_progress=False,
        )
        _comprobar_reloj(fin)
        _preparar_texto(pymupdf, document_layout, analizado)
        _quitar_cabeceras_repetidas(analizado)
        if con_imagenes:
            _extraer_imagenes(pymupdf, documento, analizado, imagenes, fin, giros)
        else:
            _sin_imagenes(analizado)
        _comprobar_reloj(fin)
        texto = analizado.to_markdown(header=True, footer=True, show_progress=False)
    finally:
        documento.close()
        pymupdf.TOOLS.reset_mupdf_warnings()
    markdown = _limpiar_markdown(texto, imagenes.rutas, enlaces)
    if len(markdown) > MAXIMO_BYTES_MARKDOWN:
        raise ErrorHerramienta("desconocido")
    # Un solo aviso: el de las páginas escaneadas gana (ver el principio del módulo).
    aviso: Aviso | None = None
    if escaneadas:
        aviso = "paginas-escaneadas"
    elif imagenes.omitidas:
        aviso = "imagenes-omitidas"
    if imagenes.zip is None:
        parcial.write_bytes(markdown)
        destino = carpeta / NOMBRE_MD
        os.replace(parcial, destino)
        return Resultado(
            ruta=destino, tipo_mime="text/markdown", nombre_sugerido=NOMBRE_MD, aviso=aviso
        )
    imagenes.zip.writestr(_entrada_zip(NOMBRE_MD), markdown, compress_type=zipfile.ZIP_DEFLATED)
    imagenes.cerrar()
    if parcial.stat().st_size > MAXIMO_BYTES_RESULTADO:
        raise ErrorHerramienta("desconocido")
    destino = carpeta / NOMBRE_ZIP
    os.replace(parcial, destino)
    return Resultado(
        ruta=destino, tipo_mime="application/zip", nombre_sugerido=NOMBRE_ZIP, aviso=aviso
    )


def _borrar_salidas(carpeta: Path) -> None:
    """Borra lo que haya escrito la conversión. Una alarma que sonara aquí (no debería: ya está
    desarmada) no lo deja a medias."""
    for nombre in (NOMBRE_PARCIAL, NOMBRE_MD, NOMBRE_ZIP, CARPETA_MOTOR):
        for _intento in range(3):
            try:
                ruta = carpeta / nombre
                if ruta.is_dir() and not ruta.is_symlink():
                    shutil.rmtree(ruta, ignore_errors=True)
                else:
                    ruta.unlink(missing_ok=True)
                break
            except _TiempoAgotado:
                continue
            except OSError:
                break


def convertir(
    entrada: Path,
    carpeta: Path,
    *,
    paginas_maximas: int,
    enlaces: Enlaces = "estandar",
    con_imagenes: bool = True,
) -> Resultado:
    """Convierte `entrada` y escribe el resultado en `carpeta`. Lanza `ErrorHerramienta` sin
    rastro de la excepción original (puede llevar la ruta o trozos del contenido) y, si falla,
    no deja nada escrito.

    `enlaces` elige cómo se enlazan las imágenes; con `con_imagenes=False` no se extrae
    ninguna y el resultado es siempre `documento.md`."""
    # Absolutas: la conversión cambia de directorio actual (`_carpeta_del_motor`).
    entrada = Path(os.path.abspath(entrada))
    carpeta = Path(os.path.abspath(carpeta))
    plazo = _plazo_s()
    if plazo <= 0:
        raise ErrorHerramienta("tiempo-agotado")
    fin = time.monotonic() + plazo
    codigo: CodigoError | None = None
    resultado: Resultado | None = None
    alarma = _Alarma()
    try:
        try:
            with _silencio():
                alarma.armar(plazo)
                resultado = _convertir(
                    entrada, carpeta, paginas_maximas, fin, enlaces, con_imagenes
                )
        except _TiempoAgotado:
            codigo = "tiempo-agotado"
        except ErrorHerramienta as error:
            codigo = error.codigo
        except Exception:
            codigo = "desconocido"
        finally:
            # Aunque sonara al salir del bloque: después de esto ya no puede sonar.
            alarma.desarmar()
    except _TiempoAgotado:
        codigo = "tiempo-agotado"
    if codigo is not None or resultado is None:
        _borrar_salidas(carpeta)
        # Fuera del except: no arrastra la excepción original.
        raise ErrorHerramienta(codigo or "desconocido")
    return resultado
