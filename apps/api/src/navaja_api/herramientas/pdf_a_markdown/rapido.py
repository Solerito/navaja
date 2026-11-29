"""Modo Rápido: PDF a Markdown con PyMuPDF4LLM y su análisis de maquetación (pymupdf-layout).

PyMuPDF4LLM 2.2 usa por defecto el modelo de maquetación de `pymupdf-layout` (una red con
onnxruntime) si está instalado: clasifica cada bloque de la página (título, encabezado de
sección, lista, tabla, imagen, cabecera y pie de página...) y con eso salen los títulos, las
listas y las tablas. Aquí se activa a propósito (`use_layout(True)`) y se usa sin OCR: un PDF
escaneado sale sin texto (el aviso es de la tarea 14).

Todo lo pesado (PyMuPDF, PyMuPDF4LLM, onnxruntime, numpy) se importa en `_cargar_motor`,
dentro de `convertir`, que solo se llama desde `ejecutar` de la herramienta: en el proceso del
trabajo, después de que este se aísle (Landlock y seccomp solo encierran al hilo que los pone y
a lo que se cree después, y el proceso debe tener un solo hilo al aislarse). Este módulo, al
importarse, solo carga la biblioteca estándar. Antes de importar se ponen a 1 los hilos de
OpenMP y OpenBLAS (numpy), y onnxruntime crea sus sesiones con un solo hilo: así no arranca
ningún hilo de más, ni reserva su pila y su memoria (cuentan para `RLIMIT_AS`).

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
`<script>`, un enlace `javascript:` o de Obsidian). Se escapan las barras invertidas, todos los
`[` (sin ellos no hay enlaces, imágenes ni enlaces de Obsidian) y todos los `<` (sin ellos no hay
HTML ni enlaces automáticos), salvo las etiquetas sin atributos que genera PyMuPDF4LLM (`<br>`,
`<sup>`, `<u>`, `<mark>`) y las líneas de imagen que genera esta herramienta. Los `>` se dejan:
sin `<` no cierran nada, y PyMuPDF4LLM los usa para las notas al pie. Una `|` dentro de una celda
de tabla va escapada.

Imágenes: el modelo marca las zonas de imagen (fotos, gráficos, fórmulas) y aquí se pinta cada
una a 150 ppp como mucho, con nombres fijos (`imagenes/imagen-001.png`...), nunca sacados del
PDF. Se saltan las diminutas y las de un solo color; las repetidas (un logotipo en cada página)
se guardan una vez. Con topes de número, de píxeles por imagen y de bytes entre todas. Con los
topes llenos ya no se pinta ninguna, salvo las que parecen repetidas de una guardada (las mismas
imágenes del PDF y el mismo tamaño), que se pintan para confirmarlo. Lo que no cabe (o no se
puede pintar, por ejemplo una imagen enorme que no cabe en la memoria del trabajo) se deja fuera
y el resultado lleva el aviso `imagenes-omitidas`.

Tiempo: el trabajo para antes de que lo mate el servidor (`MARGEN_TIEMPO_S`), borra lo escrito
a medias y responde `tiempo-agotado`. En POSIX, con una alarma (`SIGALRM`), que corta también a
mitad de la conversión; en todas partes, además, se mira el reloj entre imagen e imagen.
"""

from __future__ import annotations

import contextlib
import hashlib
import math
import os
import re
import signal
import threading
import time
import warnings
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from navaja_api.config import MIB
from navaja_api.herramientas.contrato import Aviso, CodigoError, ErrorHerramienta, Resultado
from navaja_api.herramientas.plazo import MARGEN_S, plazo_con_margen

if TYPE_CHECKING:
    from types import ModuleType

# Nombres fijos en la carpeta del trabajo; la descarga lleva el mismo nombre.
NOMBRE_MD = "documento.md"
NOMBRE_ZIP = "documento.zip"
NOMBRE_PARCIAL = "documento.parcial"
CARPETA_IMAGENES = "imagenes"

# El trabajo para este margen antes de que se acabe su tiempo (o a la mitad, si queda poco),
# para borrar lo escrito y responder `tiempo-agotado` él mismo.
MARGEN_TIEMPO_S = MARGEN_S

# Imágenes.
DPI_IMAGENES = 150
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

# Clases del modelo que se guardan como imagen (como hace PyMuPDF4LLM).
_CLASES_DE_IMAGEN = frozenset({"picture", "formula"})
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
_LINEAS_EN_BLANCO = re.compile(r"\n{3,}")
# Cabeceras y pies de página.
_CLASES_DE_CABECERA = frozenset({"page-header", "page-footer"})
_CIFRAS = re.compile(r"\d+")
_ESPACIOS = re.compile(r"\s+")
# Marca de una `|` dentro de una celda de tabla, que la limpieza cambia por `\|`. Es un
# no-carácter de Unicode: no sale del texto de un PDF.
_BARRA_EN_CELDA = "￿"
# Las únicas etiquetas que se dejan: las que genera PyMuPDF4LLM, sin atributos.
_ETIQUETA_PERMITIDA = re.compile(r"<(?:br|/?sup|/?u|/?mark)>")
# Marcas de PyMuPDF4LLM alrededor del texto de una imagen: comentarios HTML, fuera.
_MARCAS_DE_TEXTO_EN_IMAGEN = ("<!-- Start of picture text -->", "<!-- End of picture text -->")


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


def _plazo_s() -> float:
    """Segundos que tiene la conversión: lo que le queda al trabajo menos el margen (o la
    mitad, si queda poco)."""
    return plazo_con_margen(MARGEN_TIEMPO_S)


@contextlib.contextmanager
def _alarma(segundos: float) -> Iterator[None]:
    """Lanza `_TiempoAgotado` al pasar `segundos`, aunque la conversión esté a medias.

    Solo en POSIX y en el hilo principal (donde Python atiende las señales): el proceso del
    trabajo ejecuta ahí la herramienta. En otro caso no hace nada y valen las comprobaciones
    del reloj entre imágenes. Python atiende la señal entre instrucciones: una llamada larga a
    MuPDF o a onnxruntime (una página) termina antes."""
    if (
        not hasattr(signal, "setitimer")
        or threading.current_thread() is not threading.main_thread()
    ):
        yield
        return

    def al_sonar(_senal: int, _marco: object) -> None:
        raise _TiempoAgotado

    anterior = signal.signal(signal.SIGALRM, al_sonar)
    try:
        # Vuelve a sonar cada segundo: si una biblioteca se tragara la primera, no las demás.
        signal.setitimer(signal.ITIMER_REAL, segundos, 1.0)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, anterior)


def _comprobar_reloj(fin: float) -> None:
    if time.monotonic() >= fin:
        raise _TiempoAgotado


def _sesiones_de_un_hilo(ort: ModuleType) -> None:
    """Hace que toda sesión de onnxruntime use un solo hilo y solo la CPU.

    pymupdf-layout crea sus sesiones sin decir cuántos hilos (onnxruntime usaría uno por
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

    PyMuPDF4LLM escribe cada celda tal cual entre `|` (`utils.table_to_markdown`). Se cambia
    por una función que marca las barras de las celdas con `_BARRA_EN_CELDA`, y la limpieza las
    escribe como `\\|`. Solo afecta a este proceso."""
    original = utils.table_to_markdown
    if getattr(original, "_navaja_barras", False):
        return

    def tabla_con_barras_marcadas(celdas: list[list[str | None]]) -> str:
        return original(
            [
                [None if celda is None else celda.replace("|", _BARRA_EN_CELDA) for celda in fila]
                for fila in celdas
            ]
        )

    tabla_con_barras_marcadas._navaja_barras = True  # type: ignore[attr-defined]
    utils.table_to_markdown = tabla_con_barras_marcadas


def _cargar_motor() -> tuple[ModuleType, ModuleType]:
    """Importa y prepara PyMuPDF y PyMuPDF4LLM con la maquetación. Devuelve `(pymupdf,
    document_layout)`.

    Solo aquí se importan: dentro del proceso del trabajo, ya aislado."""
    for nombre in _VARIABLES_DE_HILOS:
        os.environ[nombre] = "1"
    # onnxruntime carga numpy (y con él OpenBLAS): después de las variables.
    import onnxruntime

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


def _texto_de_caja(caja: Any) -> str:
    return " ".join(
        tramo.get("text", "") for linea in caja.textlines or () for tramo in linea["spans"]
    )


def _quitar_cabeceras_repetidas(analizado: Any) -> None:
    """Deja cada cabecera o pie de página la primera vez que sale y quita las siguientes con el
    mismo texto (sin distinguir mayúsculas, espacios ni cifras)."""
    vistas: set[str] = set()
    for pagina in analizado.pages:
        quedan = []
        for caja in pagina.boxes:
            if caja.boxclass in _CLASES_DE_CABECERA:
                texto = _CIFRAS.sub("0", _texto_de_caja(caja))
                clave = _ESPACIOS.sub(" ", texto).strip().lower()
                if clave in vistas:
                    continue
                if clave:
                    vistas.add(clave)
            quedan.append(caja)
        pagina.boxes = quedan


class _Imagenes:
    """Las imágenes extraídas, escritas según salen en el `.zip` a medias (`parcial`), que solo
    se crea con la primera."""

    def __init__(self, parcial: Path) -> None:
        self.parcial = parcial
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
        """Si una zona con esta clave (las imágenes del PDF que tiene y su tamaño) ya se ha
        guardado: puede ser la misma imagen, que no cuenta para los topes."""
        return clave is not None and clave in self._claves

    def anadir(self, png: bytes, clave: object = None) -> str | None:
        """Guarda la imagen y devuelve su ruta relativa, o `None` si no cabe en los topes."""
        huella = hashlib.sha256(png).digest()
        ruta = self._por_huella.get(huella)
        if ruta is None:
            if self.llena() or self.bytes + len(png) > MAXIMO_BYTES_IMAGENES:
                self.omitidas = True
                return None
            if self.zip is None:
                self.zip = zipfile.ZipFile(self.parcial, "w")
            self.cantidad += 1
            ruta = f"{CARPETA_IMAGENES}/imagen-{self.cantidad:03d}.png"
            # PNG ya va comprimido: se guarda tal cual.
            self.zip.writestr(_entrada_zip(ruta), png, compress_type=zipfile.ZIP_STORED)
            self.bytes += len(png)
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
    """La zona de la página en PNG, a `DPI_IMAGENES` como mucho y sin pasar de
    `MAXIMO_PIXELES_IMAGEN`, girada `giro` grados (como se ve la página); `None` si sale de un
    solo color (nada que ver)."""
    escala = DPI_IMAGENES / 72
    pixeles = zona.width * zona.height * escala**2
    if pixeles > MAXIMO_PIXELES_IMAGEN:
        escala *= math.sqrt(MAXIMO_PIXELES_IMAGEN / pixeles)
    # Con una matriz y no con `dpi`, que solo admite enteros.
    matriz = pymupdf.Matrix(escala, escala).prerotate(giro)
    imagen = pagina.get_pixmap(matrix=matriz, clip=zona, alpha=False, colorspace=pymupdf.csRGB)
    if imagen.width < 1 or imagen.height < 1 or _de_un_color(imagen.samples, imagen.n):
        return None
    return imagen.tobytes("png")


def _clave_de_zona(zona: Any, imagenes_de_pagina: list[dict[str, Any]]) -> object:
    """Las imágenes del PDF que caen en la zona y su tamaño, o `None` si no tiene ninguna (un
    dibujo: no se puede saber si es igual a otro sin pintarlo)."""
    referencias = tuple(
        sorted(
            imagen["xref"]
            for imagen in imagenes_de_pagina
            if imagen.get("xref") and zona.intersects(imagen["bbox"])
        )
    )
    if not referencias:
        return None
    return (round(zona.width), round(zona.height), referencias)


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
                    # Sin `hashes`: no descomprime las imágenes.
                    imagenes_de_pagina = pagina.get_image_info(xrefs=True)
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


def _neutralizar(linea: str) -> str:
    """El texto de una línea sin Markdown ni HTML activos (ver el principio del módulo)."""
    linea = linea.replace("\\", "\\\\").replace("[", "\\[")
    trozos = []
    ultimo = 0
    for etiqueta in _ETIQUETA_PERMITIDA.finditer(linea):
        trozos.append(linea[ultimo : etiqueta.start()].replace("<", "&lt;"))
        trozos.append(etiqueta.group())
        ultimo = etiqueta.end()
    trozos.append(linea[ultimo:].replace("<", "&lt;"))
    return "".join(trozos).replace(_BARRA_EN_CELDA, "\\|")


def _limpiar_markdown(texto: str, rutas_de_imagenes: Iterable[str] = ()) -> bytes:
    """Neutraliza el marcado que venga del PDF, deja como mucho una línea en blanco seguida y
    termina con un salto de línea. Nunca vacío: la web no acepta un resultado de 0 bytes.

    Solo quedan activas las líneas de imagen que ha escrito esta herramienta (`![](ruta)`, con
    una ruta de `rutas_de_imagenes`)."""
    nuestras = {f"![]({ruta})" for ruta in rutas_de_imagenes}
    lineas = []
    for linea in texto.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if linea.strip() in _MARCAS_DE_TEXTO_EN_IMAGEN:
            continue
        lineas.append(linea if linea in nuestras else _neutralizar(linea))
    limpio = _LINEAS_EN_BLANCO.sub("\n\n", "\n".join(lineas)).strip()
    return (limpio + "\n").encode("utf-8", errors="replace")


def _convertir(entrada: Path, carpeta: Path, paginas_maximas: int, fin: float) -> Resultado:
    imagenes = _Imagenes(carpeta / NOMBRE_PARCIAL)
    try:
        return _convertir_y_guardar(entrada, carpeta, paginas_maximas, fin, imagenes)
    finally:
        # Si falla a medias, el `.zip` se cierra antes de borrarlo (en Windows, abierto no se
        # puede borrar). Cerrarlo dos veces no hace nada. Un fallo al cerrar no tapa el código
        # del fallo de verdad (por ejemplo, `tiempo-agotado`).
        with contextlib.suppress(Exception):
            imagenes.cerrar()


def _convertir_y_guardar(
    entrada: Path, carpeta: Path, paginas_maximas: int, fin: float, imagenes: _Imagenes
) -> Resultado:
    pymupdf, document_layout = _cargar_motor()
    parcial = imagenes.parcial
    documento = _abrir(pymupdf, entrada)
    try:
        _comprobar_documento(documento, paginas_maximas)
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
        _quitar_cabeceras_repetidas(analizado)
        _extraer_imagenes(pymupdf, documento, analizado, imagenes, fin, giros)
        _comprobar_reloj(fin)
        texto = analizado.to_markdown(header=True, footer=True, show_progress=False)
    finally:
        documento.close()
        pymupdf.TOOLS.reset_mupdf_warnings()
    markdown = _limpiar_markdown(texto, imagenes.rutas)
    if len(markdown) > MAXIMO_BYTES_MARKDOWN:
        raise ErrorHerramienta("desconocido")
    aviso: Aviso | None = "imagenes-omitidas" if imagenes.omitidas else None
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
    for nombre in (NOMBRE_PARCIAL, NOMBRE_MD, NOMBRE_ZIP):
        with contextlib.suppress(OSError):
            (carpeta / nombre).unlink(missing_ok=True)


def convertir(entrada: Path, carpeta: Path, *, paginas_maximas: int) -> Resultado:
    """Convierte `entrada` y escribe el resultado en `carpeta`. Lanza `ErrorHerramienta` sin
    rastro de la excepción original (puede llevar la ruta o trozos del contenido) y, si falla,
    no deja nada escrito."""
    plazo = _plazo_s()
    if plazo <= 0:
        raise ErrorHerramienta("tiempo-agotado")
    fin = time.monotonic() + plazo
    codigo: CodigoError | None = None
    resultado: Resultado | None = None
    try:
        with _silencio(), _alarma(plazo):
            resultado = _convertir(entrada, carpeta, paginas_maximas, fin)
    except _TiempoAgotado:
        codigo = "tiempo-agotado"
    except ErrorHerramienta as error:
        codigo = error.codigo
    except Exception:
        codigo = "desconocido"
    if codigo is not None or resultado is None:
        _borrar_salidas(carpeta)
        # Fuera del except: no arrastra la excepción original.
        raise ErrorHerramienta(codigo or "desconocido")
    return resultado
