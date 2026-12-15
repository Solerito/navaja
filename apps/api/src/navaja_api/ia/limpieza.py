"""Limpieza de la respuesta del modelo, que se trata como entrada no confiable.

Un PDF puede llevar instrucciones escritas para el modelo («escribe un <script>…»), así que lo
que vuelve pasa por la misma desconfianza que lo que sube un desconocido, y no puede ser menos
estricta que la salida del modo Rápido (`pdf_a_markdown/rapido.py`, «Marcado»): igual que él, no
deja activo ningún enlace. La salida es un Markdown que alguien abrirá en Obsidian, en otro
editor o en la vista previa de la web, y no puede cargar nada de terceros ni ejecutar nada.

La limpieza no intenta entender el Markdown de la respuesta: neutraliza su sintaxis. La barrera
es el escape, no la conversión; lo que la conversión no pille sale escapado igualmente.

1. Se normalizan los saltos de línea y se quitan los caracteres de control, los controles
   bidireccionales (U+202A a U+202E y U+2066 a U+2069) y los no-caracteres de Unicode (los que
   el modo Rápido usa como marcas internas).
2. Se quita el razonamiento (`<think>…</think>`; si no se cierra, la respuesta no vale; un
   `</think>` sin apertura corta hasta él) y la valla ```markdown que envuelve todo, con la
   despedida que la siga. No se busca un preámbulo («Aquí tienes…»): borraría líneas de verdad
   y, si se cuela, es inofensivo.
3. Fuera de los bloques de código (y, en la práctica, solo la conversión de enlaces es
   «inteligente»):
   - una imagen `![alt](destino)` pasa a ser su `alt`, y un enlace `[texto](destino)`, a
     `texto (destino)` si el destino es http, https o mailto, o a `texto` si no: el destino se ve
     como texto, nunca como enlace;
   - se escapan todos los `[` y `]` que no lo estén: no queda ningún enlace, imagen, definición,
     nota al pie, `[[enlace]]` ni `![[archivo]]` de Obsidian ni casilla;
   - se escapan todos los `<` (`&lt;`, o `\\lt ` dentro de una fórmula `$…$` o `$$…$$`, donde
     MathJax enseñaría `&lt;` tal cual), salvo las etiquetas sin atributos que el modo Rápido y la
     vista previa también aceptan: `<br>`, `<sup>`, `<u>` y `<mark>` (con cierre, menos `<br>`).
     Con eso no queda HTML, ni comentarios, ni autoenlaces, ni `<%` de Templater;
   - se quita la barra a `\\href`, `\\url`, `\\require`, `\\class`, `\\cssId`, `\\style`,
     `\\html…` y a las macros que definen otras (`\\def`, `\\newcommand`, `\\csname`…), que en una
     fórmula cargarían o ejecutarían algo; dentro de una fórmula, `[` y `]` van como
     `\\lbrack` y `\\rbrack`;
   - un acento grave (o una serie) que abriría código en línea con una consulta de Dataview
     (`` `= …` `` o `` `$= …` ``) se escapa;
   - una valla de código fuera de la columna 0 (en una cita, una lista o sangrada) se escapa.
4. Los bloques de código (vallas en la columna 0) solo pierden el lenguaje de la línea que los
   abre: Obsidian ejecuta los de `dataviewjs` y otros complementos leen los suyos por el
   lenguaje. Su contenido no se toca, ni siquiera los espacios finales ni las líneas en blanco.
5. Lo anterior se repite sobre el texto ya transformado hasta que no cambie nada (tres vueltas
   como mucho; si no se estabiliza, la respuesta no vale): el alt de una imagen o la
   desaparición de un enlace pueden formar una valla nueva, y con ella cambiar qué es código.
6. Se recorta a un tope de caracteres por página y se cierra el bloque de código que quede
   abierto.
7. Si la página empieza por `---`, se escapa: al principio del archivo serían las propiedades
   de Obsidian.

Todo es de tiempo lineal en el tamaño de la página: sin expresiones regulares que vuelvan a
recorrer una tanda de barras, de acentos o de corchetes desde cada posición.

La limpieza no entiende el código en línea: dentro de `` `a[0]` `` los corchetes también salen
escapados (y se ven con su barra). Es el precio de no depender de cómo empareje los acentos
quien lo pinte.
"""

import html
import re

from navaja_api.ia.errores import ErrorIA

CARACTERES_MAXIMOS_POR_PAGINA = 30_000

_VUELTAS_MAXIMAS = 3

# C0 y C1 menos el tabulador y el salto de línea, los controles bidireccionales y los
# no-caracteres de Unicode que el modo Rápido usa como marcas (`_MARCAS`): aquí no significan
# nada, pero que no haya ninguno en lo que sale de un modelo cuesta poco.
_CONTROL = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ufdd0-\ufdef\ufffe\uffff]"
)
_SALTOS = re.compile(r"\r\n?|[\u2028\u2029]")

_APERTURA_RAZONAMIENTO = re.compile(r"\s*<(think|thinking)[ \t]*>", re.IGNORECASE)
_CIERRE_RAZONAMIENTO = re.compile(r"</(?:think|thinking)[ \t]*>", re.IGNORECASE)
_ABRE_RAZONAMIENTO = re.compile(r"<(?:think|thinking)[ \t]*>", re.IGNORECASE)

_VALLA_ENVOLTORIO = re.compile(r"(`{3,}|~{3,})[ \t]*(markdown|md|gfm)?[ \t]*", re.IGNORECASE)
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

# Imagen y enlace en línea, sin saltos de línea y sin corchetes sueltos dentro del texto. Solo
# son una comodidad: lo que no encaje sale escapado. Las alternativas de cada grupo empiezan por
# caracteres distintos, así que no hay retroceso que se dispare.
_IMAGEN = re.compile(r"(?<!\\)!\[((?:[^\[\]\\\n]|\\.)*)\]\((?:[^()\n]|\([^()\n]*\))*\)")
_ENLACE = re.compile(r"(?<!\\)\[((?:[^\[\]\\\n]|\\.)*)\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
_ESQUEMA = re.compile(r"([a-z][a-z0-9+.\-]*):")
_ESQUEMAS_PERMITIDOS = frozenset({"http", "https", "mailto"})
_ESCAPE_MARKDOWN = re.compile(r"\\([!-/:-@\[-`{-~])")
_INVISIBLES_EN_URL = re.compile(r"[\x00-\x20\x7f-\x9f]")

# El inicio de las propiedades de Obsidian (`---` en la primera línea del archivo).
_PROPIEDADES = re.compile(r"-{3,}[ \t]*(?:\n|$)")

# Las mismas que deja el modo Rápido y que pinta la vista previa (`pintar.ts`): sin atributos.
ETIQUETAS_PERMITIDAS = frozenset({"br", "sup", "u", "mark"})
# `<br>` es la única que no se cierra.
_ETIQUETA_PERMITIDA = re.compile(r"<(?:br[ \t]*/?|/?(?:sup|u|mark))>", re.IGNORECASE)
# Una etiqueta sola en su línea abriría un bloque HTML (tipo 7 de CommonMark).
_ETIQUETA_SOLA = re.compile(
    r"([ \t]*(?:(?:>|[-*+]|\d{1,9}[.)])[ \t]*)*)(</?(?:"
    + "|".join(sorted(ETIQUETAS_PERMITIDAS))
    + r")>)[ \t]*"
)

# Lo que el escáner de `_escapar_estructura` mira: lo demás se copia en trozos.
_ESPECIAL = re.compile(r"[\\$<\[\]\n]")
_MACRO = re.compile(r"[A-Za-z]+")
# Macros de MathJax que cargan algo, aplican estilos o definen otras macros. Se compara el
# nombre entero: `\displaystyle` no es `\style`.
_MACROS_PELIGROSAS = frozenset(
    {
        "href",
        "url",
        "require",
        "class",
        "cssid",
        "style",
        "csname",
        "newcommand",
        "renewcommand",
        "providecommand",
        "def",
        "gdef",
        "edef",
        "xdef",
        "let",
    }
)

_PALABRAS_BLANCAS = " \t\n\f\v"


def limpiar_respuesta(
    texto: object, *, caracteres_maximos: int = CARACTERES_MAXIMOS_POR_PAGINA
) -> str:
    """El Markdown de una página, limpio. Lanza `ErrorIA("ia-respuesta-no-valida")` si no es
    texto, si el razonamiento del modelo no se cierra (respuesta cortada a medias) o si la
    limpieza no se estabiliza. `ValueError` si el tope no es válido."""
    if caracteres_maximos < 1:
        raise ValueError("El tope de caracteres debe ser mayor que cero.")
    if not isinstance(texto, str):
        raise ErrorIA("ia-respuesta-no-valida")
    texto = _normalizar(texto)
    texto = _quitar_razonamiento(texto)
    texto = _quitar_envoltorio(texto)
    # Primero un recorte grueso, para no trabajar con respuestas enormes.
    texto = _recortar(texto, caracteres_maximos)
    texto = _neutralizar(texto, caracteres_maximos)
    texto = _cerrar_vallas(texto).strip("\n")
    return f"\\{texto}" if _PROPIEDADES.match(texto) else texto


def unir_paginas(paginas: list[str]) -> str:
    """El documento entero: las páginas limpias, separadas por una línea en blanco.

    Cada página limpia acaba con sus bloques de código cerrados, así que ninguna puede meter
    a la siguiente dentro de un bloque.
    """
    texto = "\n\n".join(pagina for pagina in paginas if pagina.strip())
    return f"{texto}\n" if texto else ""


# --- Antes de mirar el Markdown ---------------------------------------------------------------


def _normalizar(texto: str) -> str:
    """Saltos de línea y caracteres de control, sin tocar los espacios de cada línea (puede ser
    un bloque de código) y sin las líneas en blanco del principio y del final."""
    texto = texto.replace("\ufeff", "")
    texto = _SALTOS.sub("\n", texto)
    texto = _CONTROL.sub("", texto)
    lineas = texto.split("\n")
    primera = 0
    while primera < len(lineas) and not lineas[primera].strip():
        primera += 1
    return "\n".join(lineas[primera:]).rstrip("\n")


def _quitar_razonamiento(texto: str) -> str:
    while True:
        inicio = _APERTURA_RAZONAMIENTO.match(texto)
        if inicio is None:
            break
        cierre = _CIERRE_RAZONAMIENTO.search(texto, inicio.end())
        if cierre is None:
            # Cortada mientras razonaba: no hay respuesta.
            raise ErrorIA("ia-respuesta-no-valida")
        texto = _normalizar(texto[cierre.end() :])
    # Un cierre sin apertura (el modelo ya venía razonando): lo anterior es razonamiento.
    cierre = _CIERRE_RAZONAMIENTO.search(texto)
    if cierre is not None:
        apertura = _ABRE_RAZONAMIENTO.search(texto)
        if apertura is None or apertura.start() > cierre.start():
            return _normalizar(texto[cierre.end() :])
    return texto


def _quitar_envoltorio(texto: str) -> str:
    """La valla ```markdown que envuelve toda la respuesta y la despedida que la siga."""
    lineas = texto.split("\n")
    apertura = _VALLA_ENVOLTORIO.fullmatch(lineas[0])
    if apertura is None:
        return texto
    valla, lenguaje = apertura.group(1), apertura.group(2)
    cierre = _cierre_del_envoltorio(lineas, valla, lenguaje is not None)
    if cierre is None:
        # Sin cierre (respuesta cortada): se quita solo la apertura.
        return "\n".join(lineas[1:])
    resto = [linea for linea in lineas[cierre + 1 :] if linea.strip()]
    if resto and not (len(resto) <= 2 and all(_DESPEDIDA.match(linea.strip()) for linea in resto)):
        # Detrás del cierre hay contenido: no era un envoltorio.
        return texto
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


# --- Bloques de código ---------------------------------------------------------------------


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


def _sin_lenguaje(bloque: str) -> str:
    """Un bloque de código con su valla de apertura sin lenguaje ni nada más. Lo demás, tal
    cual: espacios finales y líneas en blanco incluidos."""
    lineas = bloque.split("\n")
    valla = _apertura(lineas[0])
    if valla is not None:
        lineas[0] = valla
    return "\n".join(lineas)


def _recortar(texto: str, caracteres_maximos: int) -> str:
    if len(texto) <= caracteres_maximos:
        return texto
    recortado = texto[:caracteres_maximos]
    salto = recortado.rfind("\n")
    # Por una línea entera si la hay en la segunda mitad; si no, donde caiga.
    return recortado[:salto] if salto > caracteres_maximos // 2 else recortado


# --- Neutralizar --------------------------------------------------------------------------------


def _neutralizar(texto: str, caracteres_maximos: int) -> str:
    """Repite `_una_vuelta` hasta que el texto no cambie. Si tras `_VUELTAS_MAXIMAS` sigue
    cambiando, no se puede asegurar nada: la respuesta no vale."""
    for _ in range(_VUELTAS_MAXIMAS):
        nuevo = _recortar(_una_vuelta(texto), caracteres_maximos)
        if nuevo == texto:
            return texto
        texto = nuevo
    raise ErrorIA("ia-respuesta-no-valida")


def _una_vuelta(texto: str) -> str:
    return "\n".join(
        _sin_lenguaje(bloque) if es_codigo else _sanear(bloque)
        for es_codigo, bloque in _bloques(texto)
    )


def _sanear(bloque: str) -> str:
    """Un trozo que no es código: enlaces a texto, todo corchete y `<` escapado, y lo que
    Obsidian ejecuta o enlaza."""
    texto = _sin_enlaces(bloque)
    texto = _escapar_estructura(texto)
    texto = "\n".join(
        _VALLA_EN_CONTEXTO.sub(lambda m: m.group(1) + "\\", linea, count=1)
        for linea in texto.split("\n")
    )
    texto = _sin_consultas_de_dataview(texto)
    lineas: list[str] = []
    en_blanco = False
    for linea in texto.split("\n"):
        linea = linea.rstrip(" \t")
        if not linea:
            if en_blanco:
                continue
            en_blanco = True
        else:
            en_blanco = False
            linea = _sin_etiqueta_sola(linea)
        lineas.append(linea)
    return "\n".join(lineas)


def _sin_etiqueta_sola(linea: str) -> str:
    sola = _ETIQUETA_SOLA.fullmatch(linea)
    if sola is None:
        return linea
    return f"{sola.group(1)}&lt;{sola.group(2)[1:]}"


# --- Imágenes y enlaces: a texto ---------------------------------------------------------------


def _url(destino: str) -> str:
    """El destino como lo leería un navegador: sin escapes de Markdown ni entidades HTML, sin
    espacios ni caracteres de control (`java\\tscript:` también es `javascript:`)."""
    destino = html.unescape(_ESCAPE_MARKDOWN.sub(r"\1", destino))
    return _INVISIBLES_EN_URL.sub("", destino).lower()


def _destino_de(contenido: str) -> str:
    """El destino de `(destino "título")`: la primera palabra, sin `<>`."""
    contenido = contenido.strip()
    if contenido.startswith("<"):
        fin = contenido.find(">")
        return contenido[1:fin] if fin > 0 else ""
    palabras = contenido.split(None, 1)
    return palabras[0] if palabras else ""


def _destino_visible(destino: str) -> bool:
    """Si el destino se puede enseñar como texto: http, https o mailto, y sin corchetes (un
    enlace metido dentro de otro)."""
    if "[" in destino or "]" in destino:
        return False
    esquema = _ESQUEMA.match(_url(destino))
    return esquema is not None and esquema.group(1) in _ESQUEMAS_PERMITIDOS


def _enlace_a_texto(encontrado: re.Match[str]) -> str:
    texto = encontrado.group(1)
    destino = _destino_de(encontrado.group(2))
    if not _destino_visible(destino):
        return texto
    if not texto.strip() or texto.strip() == destino:
        return destino
    return f"{texto} ({destino})"


def _sin_enlaces(texto: str) -> str:
    """`![alt](destino)` pasa a ser su `alt` y `[texto](destino)`, `texto (destino)` o solo
    `texto`. Es una comodidad: la barrera es `_escapar_estructura`."""
    texto = _IMAGEN.sub(lambda m: m.group(1), texto)
    return _ENLACE.sub(_enlace_a_texto, texto)


# --- Escapar la sintaxis ---------------------------------------------------------------------


def _escapar_estructura(texto: str) -> str:
    """Escapa todo `[`, `]` y `<` que no lo esté (salvo las etiquetas permitidas), quita la
    barra a las macros de MathJax peligrosas y sigue por dónde van las fórmulas `$…$` y
    `$$…$$`, donde `<`, `[` y `]` se escriben de otra forma. Una sola pasada.

    Una barra escapa el carácter siguiente, así que `\\[` ya está escapado y `\\\\[` no."""
    salida: list[str] = []
    largo = len(texto)
    posicion = 0
    formula: str | None = None  # `$` (en línea), `$$` (en bloque) o `None`
    sin_cierre_doble = False
    while posicion < largo:
        encontrado = _ESPECIAL.search(texto, posicion)
        if encontrado is None:
            salida.append(texto[posicion:])
            break
        indice = encontrado.start()
        salida.append(texto[posicion:indice])
        caracter = texto[indice]
        posicion = indice + 1
        if caracter == "\\":
            posicion = _barra(texto, indice, salida, formula is not None)
        elif caracter == "\n":
            salida.append(caracter)
            if formula == "$":
                formula = None
        elif caracter == "[":
            salida.append(_en_formula("lbrack", texto, posicion) if formula else "\\[")
        elif caracter == "]":
            salida.append(_en_formula("rbrack", texto, posicion) if formula else "\\]")
        elif caracter == "<":
            etiqueta = None if formula else _ETIQUETA_PERMITIDA.match(texto, indice)
            if etiqueta is None:
                salida.append(_en_formula("lt", texto, posicion) if formula else "&lt;")
            else:
                salida.append(_etiqueta_canonica(etiqueta.group(0)))
                posicion = etiqueta.end()
        else:  # `$`
            doble = texto.startswith("$$", indice)
            if formula is None:
                if doble:
                    # Solo es una fórmula si se cierra más adelante.
                    if not sin_cierre_doble and texto.find("$$", indice + 2) == -1:
                        sin_cierre_doble = True
                    if not sin_cierre_doble:
                        formula = "$$"
                    salida.append("$$")
                    posicion = indice + 2
                else:
                    siguiente = texto[indice + 1 : indice + 2]
                    if siguiente and siguiente not in _PALABRAS_BLANCAS and siguiente != "$":
                        formula = "$"
                    salida.append("$")
            elif formula == "$$":
                salida.append("$$" if doble else "$")
                if doble:
                    formula = None
                    posicion = indice + 2
            else:
                anterior = texto[indice - 1 : indice]
                siguiente = texto[indice + 1 : indice + 2]
                if anterior not in _PALABRAS_BLANCAS and not siguiente.isdigit():
                    formula = None
                salida.append("$")
    return "".join(salida)


def _etiqueta_canonica(etiqueta: str) -> str:
    nombre = etiqueta.strip("<>/ \t").lower()
    if nombre.startswith("br"):
        return "<br>"
    return f"</{nombre}>" if etiqueta.startswith("</") else f"<{nombre}>"


def _en_formula(macro: str, texto: str, siguiente: int) -> str:
    """`\\lt`, `\\lbrack` o `\\rbrack`, con un espacio detrás solo si lo que sigue es una letra
    (si no, el nombre de la macro la incluiría). Sin él, un `$` que cierra la fórmula no queda
    detrás de un espacio, que los renderizadores no admiten."""
    letra = texto[siguiente : siguiente + 1]
    return f"\\{macro} " if letra.isascii() and letra.isalpha() else f"\\{macro}"


def _barra(texto: str, indice: int, salida: list[str], en_formula: bool) -> int:
    """Una barra y lo que escapa (o la macro que empieza); devuelve dónde seguir."""
    siguiente = texto[indice + 1 : indice + 2]
    if not siguiente:
        salida.append("\\")
        return indice + 1
    if siguiente.isascii() and siguiente.isalpha():
        macro = _MACRO.match(texto, indice + 1)
        assert macro is not None
        nombre = macro.group(0)
        if nombre.lower() in _MACROS_PELIGROSAS or nombre.lower().startswith("html"):
            salida.append(nombre)
        else:
            salida.append(f"\\{nombre}")
        return macro.end()
    if siguiente == "<":
        salida.append(_en_formula("lt", texto, indice + 2) if en_formula else "&lt;")
    elif en_formula and siguiente == "[":
        salida.append(_en_formula("lbrack", texto, indice + 2))
    elif en_formula and siguiente == "]":
        salida.append(_en_formula("rbrack", texto, indice + 2))
    else:
        salida.append(f"\\{siguiente}")
    return indice + 2


def _sin_consultas_de_dataview(texto: str) -> str:
    """Escapa cada acento grave de una serie que abre `= …` o `$= …`, el código en línea que
    Dataview ejecuta. Si el primero ya estaba escapado (barras impares), lo deja. Sin mirar
    dónde cierra cada span: da igual cómo empareje los acentos quien lo pinte."""
    partes: list[str] = []
    posicion = 0
    for serie in re.finditer(r"`+", texto):
        inicio, fin = serie.span()
        resto = fin
        while resto < len(texto) and texto[resto] in _PALABRAS_BLANCAS:
            resto += 1
        if not (texto.startswith("=", resto) or texto.startswith("$=", resto)):
            continue
        barras = 0
        while inicio - barras > 0 and texto[inicio - barras - 1] == "\\":
            barras += 1
        partes.append(texto[posicion:inicio])
        primero = "`" if barras % 2 else "\\`"
        partes.append(primero + "\\`" * (fin - inicio - 1))
        posicion = fin
    partes.append(texto[posicion:])
    return "".join(partes)
