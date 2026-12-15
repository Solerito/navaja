"""Limpieza de la respuesta del modelo, que se trata como entrada no confiable.

Un PDF puede llevar instrucciones escritas para el modelo («escribe un <script>…»), así que lo
que vuelve pasa por la misma desconfianza que lo que sube un desconocido, y no puede ser menos
estricta que la salida del modo Rápido (`pdf_a_markdown/rapido.py`, «Marcado»). La salida es un
Markdown que alguien abrirá en Obsidian, en otro editor o en la vista previa de la web, y no
puede cargar nada de terceros ni ejecutar nada:

1. Se normalizan los saltos de línea y se quitan los caracteres de control y los
   no-caracteres de Unicode (los que el modo Rápido usa como marcas internas).
2. Se quita el razonamiento (`<think>…</think>`); si no se cierra, la respuesta no vale.
3. Se quitan el preámbulo («Aquí tienes…»), la valla ```markdown que envuelve todo y la
   despedida que la siga.
4. En los bloques de código solo se toca la línea que los abre: se quita el lenguaje. Obsidian
   ejecuta los de `dataviewjs` y otros complementos leen los suyos por el lenguaje.
5. Fuera de los bloques de código:
   - toda imagen se cambia por su texto alternativo (el modelo no puede devolver imágenes
     reales, y una imagen remota cargaría algo de terceros) y el resto de `![` se escapa;
   - los enlaces solo pueden ir a http, https, mailto, tel o a un ancla (`#…`); los demás
     (`javascript:`, `obsidian:`, `data:`, una ruta…) van a `#`. Los enlaces internos de
     Obsidian (`[[nota]]`, `![[archivo]]`) se escapan;
   - todo `<` que pueda abrir HTML se escapa, salvo las etiquetas sin atributos que el modo
     Rápido también deja (`<br>`, `<sup>`, `<u>`, `<mark>`) y los enlaces `<https://…>`;
   - un acento grave que abriría código en línea con una consulta de Dataview (`` `= …` `` o
     `` `$= …` ``) se escapa.
6. Se recorta a un tope de caracteres por página y se cierra el bloque de código que quede
   abierto.
7. Si la página empieza por `---`, se escapa: al principio del archivo serían las propiedades
   de Obsidian.

Para que lo que aquí se considera código coincida con lo que considera código quien lo pinte
(CommonMark), solo cuentan como bloques de código las vallas en la columna 0. Cualquier otra
línea que pudiera abrir una valla (sangrada, en una cita o en una lista) se escapa. Así, con
el HTML ya escapado, no queda ningún contexto en el que un bloque de código empiece o acabe
en otro sitio. El precio es que el `<` dentro de `código en línea` también se escapa.
"""

import html
import re

from navaja_api.ia.errores import ErrorIA

CARACTERES_MAXIMOS_POR_PAGINA = 30_000

# C0 y C1 menos el tabulador y el salto de línea.
# Y los no-caracteres de Unicode que el modo Rápido usa como marcas (`_MARCAS`): aquí no
# significan nada, pero que no haya ninguno en lo que sale de un modelo cuesta poco.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufdd0-\ufdef\ufffe\uffff]")
_SALTOS = re.compile(r"\r\n?|[\u2028\u2029]")

_RAZONAMIENTO = re.compile(r"\A\s*<(think|thinking)>", re.IGNORECASE)

_VALLA_ENVOLTORIO = re.compile(r"(`{3,}|~{3,})[ \t]*(markdown|md|gfm)?[ \t]*", re.IGNORECASE)
_RECONOCIMIENTO = re.compile(
    # Solo las que no pueden ser la primera línea de una página de verdad.
    r"(?:¡\s*)?(?:claro|por supuesto|de acuerdo|sure|certainly|of course)\s*[.!:]*",
    re.IGNORECASE,
)
_ARRANQUE = re.compile(
    r"(?:¡\s*)?(?:(?:claro|por supuesto|de acuerdo|perfecto|sure|certainly|of course|okay|ok)"
    r"\s*[,.!]*\s*)?"
    r"(?:aqu[ií]\s+(?:tienes|tiene|est[aá]n?|va)|a\s+continuaci[oó]n|here\s+(?:is|are)|here's"
    r"|below\s+is|the\s+following\s+is|this\s+is)\b",
    re.IGNORECASE,
)
_PALABRAS_DE_PREAMBULO = re.compile(
    r"markdown|transcrip|conversi|convert|contenido|content|p[aá]gina|page|texto|text"
    r"|documento|document|imagen|image",
    re.IGNORECASE,
)
_DESPEDIDA = re.compile(
    r"(?:espero\b|si\s+necesitas|av[ií]same|d[ií]me\s+si|let\s+me\s+know|i\s+hope|hope\s+this"
    r"|if\s+you\s+need|feel\s+free|nota:|note:)",
    re.IGNORECASE,
)

# Valla de código en la columna 0 (CommonMark admite hasta 3 espacios: esas se escapan).
_APERTURA = re.compile(r"(`{3,}|~{3,})(.*)")
_CIERRE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*")
# Línea que podría abrir una valla en otro contexto: sangrada, en una cita o en una lista.
_VALLA_EN_CONTEXTO = re.compile(r"^([ \t]*(?:(?:>|[-*+]|\d{1,9}[.)])[ \t]*)*)(?=`{3}|~{3})")

_ESQUEMA = re.compile(r"([a-z][a-z0-9+.\-]*):")
_ESQUEMAS_PERMITIDOS = frozenset({"http", "https", "mailto", "tel"})
_SIN_ESCAPAR = r"(?<!\\)((?:\\\\)*)"
_IMAGEN = re.compile(_SIN_ESCAPAR + r"!\[")
_DEFINICION = re.compile(
    # Contenedores (cita, lista), etiqueta sin `^` (las notas al pie no son enlaces), y el
    # destino en la misma línea o en la siguiente.
    r"^([ \t]*(?:(?:>|[-*+]|\d{1,9}[.)])[ \t]*)*"
    r"\[(?!\^)(?:[^\[\]\\\n]|\\.){1,999}\]:[ \t]*\n?[ \t]*)"
    r"(<[^<>\n]*>|\S+)",
    re.MULTILINE,
)
_ESCAPE_MARKDOWN = re.compile(r"\\([!-/:-@\[-`{-~])")
_INVISIBLES_EN_URL = re.compile(r"[\x00-\x20\x7f-\x9f]")
# El inicio de las propiedades de Obsidian (`---` en la primera línea del archivo).
_PROPIEDADES = re.compile(r"-{3,}[ \t]*(?:\n|$)")
# Un `[` suelto o varios; los `[[` los vuelve a mirar `_sin_enlaces_internos`.
_CORCHETE = re.compile(r"(\\*)\[")
# Un acento grave (o una serie) que abriría código en línea con una consulta de Dataview:
# `` `= … ` `` o `` `$= … ` ``. Con barras delante, el primer acento puede estar ya escapado.
_CONSULTA_DE_DATAVIEW = re.compile(r"(\\*)(`+)(?=\s*\$?=)")

# Las mismas que deja el modo Rápido y que pinta la vista previa (`pintar.ts`): sin atributos.
ETIQUETAS_PERMITIDAS = frozenset({"br", "sup", "u", "mark"})
# `<br>` es la única que no se cierra.
_ETIQUETAS_SIN_CIERRE = frozenset({"br"})
_ETIQUETA = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?=[\s/>])(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>")
_AUTOENLACE = re.compile(r"<(?:https?|mailto):[^<>\x00-\x20]*>", re.IGNORECASE)
_PUEDE_ABRIR_HTML = re.compile(r"[A-Za-z/!?]")
# Una etiqueta sola en su línea abriría un bloque HTML (tipo 7 de CommonMark).
_ETIQUETA_SOLA = re.compile(
    r"([ \t]*(?:(?:>|[-*+]|\d{1,9}[.)])[ \t]*)*)(</?(?:"
    + "|".join(sorted(ETIQUETAS_PERMITIDAS))
    + r")>)[ \t]*"
)


def limpiar_respuesta(
    texto: object, *, caracteres_maximos: int = CARACTERES_MAXIMOS_POR_PAGINA
) -> str:
    """El Markdown de una página, limpio. Lanza `ErrorIA("ia-respuesta-no-valida")` si no es
    texto o si el razonamiento del modelo no se cierra (respuesta cortada a medias)."""
    if not isinstance(texto, str) or caracteres_maximos < 1:
        raise ErrorIA("ia-respuesta-no-valida")
    texto = _normalizar(texto)
    texto = _quitar_razonamiento(texto)
    texto = _quitar_envoltorio(texto)
    # Primero un recorte grueso, para no trabajar con respuestas enormes.
    texto = _recortar(texto, caracteres_maximos)
    texto = "\n".join(
        _sin_lenguaje(bloque) if es_codigo else _sanear(bloque)
        for es_codigo, bloque in _bloques(texto)
    )
    # Escapar alarga el texto: se recorta otra vez y se cierra la valla que quede abierta.
    texto = _cerrar_vallas(_recortar(texto, caracteres_maximos)).strip("\n")
    return f"\\{texto}" if _PROPIEDADES.match(texto) else texto


def unir_paginas(paginas: list[str]) -> str:
    """El documento entero: las páginas limpias, separadas por una línea en blanco.

    Cada página limpia acaba con sus bloques de código cerrados, así que ninguna puede meter
    a la siguiente dentro de un bloque.
    """
    texto = "\n\n".join(pagina for pagina in paginas if pagina.strip())
    return f"{texto}\n" if texto else ""


def _normalizar(texto: str) -> str:
    texto = texto.replace("\ufeff", "")
    texto = _SALTOS.sub("\n", texto)
    texto = _CONTROL.sub("", texto)
    texto = "\n".join(linea.rstrip(" \t") for linea in texto.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", texto).strip("\n")


def _quitar_razonamiento(texto: str) -> str:
    inicio = _RAZONAMIENTO.match(texto)
    if inicio is None:
        return texto
    cierre = re.search(rf"</{inicio.group(1)}\s*>", texto, re.IGNORECASE)
    if cierre is None:
        # Cortada mientras razonaba: no hay respuesta.
        raise ErrorIA("ia-respuesta-no-valida")
    return texto[cierre.end() :].strip("\n")


def _es_preambulo(linea: str) -> bool:
    linea = linea.strip()
    if not linea or len(linea) > 160:
        return False
    if _RECONOCIMIENTO.fullmatch(linea):
        return True
    if not _ARRANQUE.match(linea) or not _PALABRAS_DE_PREAMBULO.search(linea):
        return False
    return linea.endswith((":", ".", "!")) or "markdown" in linea.lower()


def _quitar_envoltorio(texto: str) -> str:
    lineas = texto.split("\n")
    # Preámbulo: hasta dos líneas («¡Claro!» y «Aquí tienes la página en Markdown:»).
    for _ in range(2):
        if lineas and _es_preambulo(lineas[0]):
            lineas.pop(0)
            while lineas and not lineas[0].strip():
                lineas.pop(0)
    if not lineas:
        return ""
    apertura = _VALLA_ENVOLTORIO.fullmatch(lineas[0])
    if apertura is None:
        return "\n".join(lineas)
    valla, lenguaje = apertura.group(1), apertura.group(2)
    cierre = _cierre_del_envoltorio(lineas, valla, lenguaje is not None)
    if cierre is None:
        # Sin cierre (respuesta cortada): se quita solo la apertura.
        return "\n".join(lineas[1:])
    resto = [linea for linea in lineas[cierre + 1 :] if linea.strip()]
    if resto and not (len(resto) <= 2 and all(_DESPEDIDA.match(linea.strip()) for linea in resto)):
        # Detrás del cierre hay contenido: no era un envoltorio.
        return "\n".join(lineas)
    return "\n".join(lineas[1:cierre])


def _cierre_del_envoltorio(lineas: list[str], valla: str, con_lenguaje: bool) -> int | None:
    """Índice de la línea que cierra la valla de la primera línea.

    Con `markdown` como lenguaje, la última valla de cierre: dentro suele haber bloques de
    código anidados. Sin lenguaje, la primera: si luego hay más texto, no era un envoltorio.
    """
    cierres = [indice for indice in range(1, len(lineas)) if _es_cierre(lineas[indice], valla)]
    if not cierres:
        return None
    return cierres[-1] if con_lenguaje else cierres[0]


def _es_cierre(linea: str, valla: str) -> bool:
    cierre = _CIERRE.fullmatch(linea)
    return (
        cierre is not None and cierre.group(1)[0] == valla[0] and len(cierre.group(1)) >= len(valla)
    )


def _apertura(linea: str) -> str | None:
    """La valla si la línea abre un bloque de código en la columna 0."""
    apertura = _APERTURA.fullmatch(linea)
    if apertura is None:
        return None
    valla, info = apertura.group(1), apertura.group(2)
    # Tras una valla de comillas invertidas, otra comilla invertida no la deja ser valla.
    if valla[0] == "`" and "`" in info:
        return None
    return valla


def _bloques(texto: str) -> list[tuple[bool, str]]:
    """El texto en trozos: (es código, texto). Los de código incluyen sus vallas."""
    bloques: list[tuple[bool, str]] = []
    actual: list[str] = []
    valla: str | None = None
    for linea in texto.split("\n"):
        if valla is None:
            nueva = _apertura(linea)
            if nueva is None:
                actual.append(linea)
                continue
            if actual:
                bloques.append((False, "\n".join(actual)))
            actual, valla = [linea], nueva
        else:
            actual.append(linea)
            if _es_cierre(linea, valla):
                bloques.append((True, "\n".join(actual)))
                actual, valla = [], None
    if actual:
        bloques.append((valla is not None, "\n".join(actual)))
    return bloques


def _valla_abierta(texto: str) -> str | None:
    """La valla del bloque de código que queda abierto al final, si lo hay."""
    valla: str | None = None
    for linea in texto.split("\n"):
        if valla is None:
            valla = _apertura(linea)
        elif _es_cierre(linea, valla):
            valla = None
    return valla


def _cerrar_vallas(texto: str) -> str:
    valla = _valla_abierta(texto)
    return texto if valla is None else f"{texto}\n{valla}"


def _recortar(texto: str, caracteres_maximos: int) -> str:
    if len(texto) <= caracteres_maximos:
        return texto
    recortado = texto[:caracteres_maximos]
    salto = recortado.rfind("\n")
    # Por una línea entera si la hay en la segunda mitad; si no, donde caiga.
    return recortado[:salto] if salto > caracteres_maximos // 2 else recortado


def _sin_lenguaje(bloque: str) -> str:
    """Un bloque de código con su valla de apertura sin lenguaje ni nada más."""
    lineas = bloque.split("\n")
    valla = _apertura(lineas[0])
    if valla is not None:
        lineas[0] = valla
    return "\n".join(lineas)


def _sanear(texto: str) -> str:
    """Un trozo que no es código: vallas en otro contexto, imágenes, enlaces, HTML y lo que
    Obsidian ejecuta o enlaza."""
    texto = "\n".join(
        _VALLA_EN_CONTEXTO.sub(lambda m: m.group(1) + "\\", linea, count=1)
        for linea in texto.split("\n")
    )
    texto = _sin_imagenes(texto)
    texto = _enlaces_seguros(texto)
    texto = _DEFINICION.sub(
        lambda m: m.group(1) + ("#" if _destino_peligroso(m.group(2)) else m.group(2)), texto
    )
    texto = _sin_enlaces_internos(texto)
    texto = _CONSULTA_DE_DATAVIEW.sub(_escapar_consulta, texto)
    texto = _escapar_html(texto)
    return "\n".join(_sin_etiqueta_sola(linea) for linea in texto.split("\n"))


# --- Imágenes y enlaces -----------------------------------------------------------------


def _corchete_de_cierre(texto: str, inicio: int) -> int | None:
    """Índice del `]` que cierra el `[` de `inicio`, con corchetes anidados y escapes."""
    profundidad = 0
    indice = inicio
    while indice < len(texto) and indice - inicio < 2000:
        caracter = texto[indice]
        if caracter == "\\":
            indice += 2
            continue
        if caracter == "[":
            profundidad += 1
        elif caracter == "]":
            profundidad -= 1
            if profundidad == 0:
                return indice
        indice += 1
    return None


def _destino(texto: str, inicio: int) -> tuple[int, int, int] | None:
    """Tras `](`: (inicio del destino, fin del destino, fin del enlace tras el `)`).

    Admite `<destino>`, paréntesis equilibrados, escapes y un título entre comillas o
    paréntesis. `None` si no es un destino de enlace bien formado.
    """
    indice = inicio
    longitud = len(texto)
    indice = _saltar_espacios(texto, indice)
    desde = indice
    if indice < longitud and texto[indice] == "<":
        fin = texto.find(">", indice)
        if fin == -1 or "\n" in texto[indice:fin]:
            return None
        hasta = fin + 1
        indice = hasta
    else:
        profundidad = 0
        while indice < longitud:
            caracter = texto[indice]
            if caracter == "\\":
                indice += 2
                continue
            if caracter in " \t\n" or ord(caracter) < 0x20:
                break
            if caracter == "(":
                profundidad += 1
            elif caracter == ")":
                if profundidad == 0:
                    break
                profundidad -= 1
            indice += 1
        hasta = min(indice, longitud)
        indice = hasta
    indice = _saltar_espacios(texto, indice)
    if indice < longitud and texto[indice] in "\"'(":
        cierre = {'"': '"', "'": "'", "(": ")"}[texto[indice]]
        fin = indice + 1
        while fin < longitud and texto[fin] != cierre:
            fin += 2 if texto[fin] == "\\" else 1
        if fin >= longitud:
            return None
        indice = _saltar_espacios(texto, fin + 1)
    if indice < longitud and texto[indice] == ")":
        return desde, hasta, indice + 1
    return None


def _saltar_espacios(texto: str, indice: int) -> int:
    """Espacios y tabuladores, y como mucho un salto de línea."""
    salto = False
    while indice < len(texto) and texto[indice] in " \t\n":
        if texto[indice] == "\n":
            if salto:
                break
            salto = True
        indice += 1
    return indice


def _url(destino: str) -> str:
    """El destino como lo leería un navegador: sin `<>`, sin escapes de Markdown ni entidades
    HTML, sin espacios ni caracteres de control (`java\\tscript:` también es `javascript:`)."""
    if destino.startswith("<") and destino.endswith(">"):
        destino = destino[1:-1]
    destino = html.unescape(_ESCAPE_MARKDOWN.sub(r"\1", destino))
    return _INVISIBLES_EN_URL.sub("", destino).lower()


def _destino_peligroso(destino: str, *, solo_esquema: bool = False) -> bool:
    """Un esquema que no es http, https, mailto ni tel; y, salvo con `solo_esquema`, una ruta
    (también `//servidor`): el PDF no tiene a qué enlazar que no sea una dirección o un ancla."""
    url = _url(destino)
    esquema = _ESQUEMA.match(url)
    if esquema is not None:
        return esquema.group(1) not in _ESQUEMAS_PERMITIDOS
    return not solo_esquema and bool(url) and not url.startswith("#")


def _sin_imagenes(texto: str) -> str:
    """`![texto](destino)` pasa a ser solo su texto; cualquier otro `![` se escapa (`\\![`),
    con lo que deja de ser una imagen y como mucho queda un enlace."""
    partes: list[str] = []
    posicion = 0
    for imagen in _IMAGEN.finditer(texto):
        inicio = imagen.end() - 1  # el `[`
        if imagen.start() < posicion:
            continue
        cierre = _corchete_de_cierre(texto, inicio)
        if cierre is None or texto[cierre + 1 : cierre + 2] != "(":
            continue
        destino = _destino(texto, cierre + 2)
        if destino is None:
            continue
        partes.append(texto[posicion : imagen.start()] + imagen.group(1))
        partes.append(texto[inicio + 1 : cierre])
        posicion = destino[2]
    partes.append(texto[posicion:])
    texto = "".join(partes)
    return _IMAGEN.sub(lambda m: m.group(1) + "\\![", texto)


def _enlaces_seguros(texto: str) -> str:
    """En cada `](destino)`, un destino con un esquema no permitido, o que es una ruta, pasa a
    ser `#`."""
    partes: list[str] = []
    posicion = 0
    while True:
        encontrado = texto.find("](", posicion)
        if encontrado == -1:
            break
        destino = _destino(texto, encontrado + 2)
        bien_formado = destino is not None
        if destino is None:
            # Sin forma de destino: se mira igualmente lo que sigue hasta un espacio o `)`.
            fin = encontrado + 2
            while fin < len(texto) and texto[fin] not in " \t\n)":
                fin += 1
            destino = (encontrado + 2, fin, fin)
        desde, hasta, _ = destino
        partes.append(texto[posicion:desde])
        valor = texto[desde:hasta]
        # Sin forma de destino no es un enlace para CommonMark: solo se vigila el esquema.
        partes.append("#" if _destino_peligroso(valor, solo_esquema=not bien_formado) else valor)
        posicion = hasta
    partes.append(texto[posicion:])
    return "".join(partes)


# --- Obsidian ---------------------------------------------------------------------------


def _sin_enlaces_internos(texto: str) -> str:
    """Escapa los `[` de cada `[[`: `[[nota]]` y `![[archivo]]` son enlaces e inserciones de
    Obsidian, y el modo Rápido escapa todos los `[`. Con un `[` ya escapado al lado, el otro
    también: así no queda ningún par de corchetes seguidos sin escapar."""

    def escapar(encontrado: re.Match[str]) -> str:
        barras = encontrado.group(1)
        corchete = encontrado.end() - 1
        seguido = texto[corchete + 1 : corchete + 2] == "["
        detras = not barras and corchete > 0 and texto[corchete - 1] == "["
        if (seguido or detras) and len(barras) % 2 == 0:
            return f"{barras}\\["
        return encontrado.group(0)

    return _CORCHETE.sub(escapar, texto)


def _escapar_consulta(encontrado: re.Match[str]) -> str:
    """Escapa cada acento grave de una serie que abre `= …` o `$= …`, el código en línea que
    Dataview ejecuta. Si el primero ya estaba escapado (barras impares), lo deja. Sin mirar
    dónde cierra cada span: da igual cómo empareje los acentos quien lo pinte."""
    barras, acentos = encontrado.groups()
    primero = "`" if len(barras) % 2 else "\\`"
    return barras + primero + "\\`" * (len(acentos) - 1)


# --- HTML -------------------------------------------------------------------------------


def _etiqueta_permitida(etiqueta: re.Match[str]) -> bool:
    """Una de `ETIQUETAS_PERMITIDAS`: `<br>` y `<br/>` (sin cierre `</br>`) y, para las demás,
    `<x>` y `</x>` (sin `<x/>`, que quedaría abierta)."""
    nombre = etiqueta.group(2).lower()
    if nombre not in ETIQUETAS_PERMITIDAS:
        return False
    autocerrada = etiqueta.group(0).endswith("/>")
    if nombre in _ETIQUETAS_SIN_CIERRE:
        return not etiqueta.group(1)
    return not autocerrada


def _escapar_html(texto: str) -> str:
    partes: list[str] = []
    posicion = 0
    while True:
        menor = texto.find("<", posicion)
        if menor == -1:
            break
        partes.append(texto[posicion:menor])
        autoenlace = _AUTOENLACE.match(texto, menor)
        etiqueta = _ETIQUETA.match(texto, menor)
        if autoenlace is not None:
            partes.append(autoenlace.group(0))
            posicion = autoenlace.end()
        elif etiqueta is not None and _etiqueta_permitida(etiqueta):
            # Sin atributos: ni `on…=`, ni `style`, ni `src`.
            partes.append(f"<{etiqueta.group(1)}{etiqueta.group(2).lower()}>")
            posicion = etiqueta.end()
        elif _PUEDE_ABRIR_HTML.match(texto, menor + 1):
            partes.append("&lt;")
            posicion = menor + 1
        else:
            partes.append("<")
            posicion = menor + 1
    partes.append(texto[posicion:])
    return "".join(partes)


def _sin_etiqueta_sola(linea: str) -> str:
    sola = _ETIQUETA_SOLA.fullmatch(linea)
    if sola is None:
        return linea
    return f"{sola.group(1)}&lt;{sola.group(2)[1:]}"
