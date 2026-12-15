"""Limpieza de la respuesta del modelo: entrada no confiable, casos raros incluidos.

La limpieza no entiende el Markdown, lo neutraliza: fuera de los bloques de código no queda ningún
`[`, `]` ni `<` sin escapar (salvo las cuatro etiquetas del modo Rápido), ni consulta de Dataview,
ni valla con lenguaje. Las pruebas de enlaces e imágenes comprueban la comodidad de convertirlos
a texto; la barrera es lo que se comprueba en `_nada_activo`.
"""

import re
import time

import pytest

from navaja_api.ia.errores import ErrorIA
from navaja_api.ia.limpieza import (
    CARACTERES_MAXIMOS_POR_PAGINA,
    ETIQUETAS_PERMITIDAS,
    _bloques,
    limpiar_respuesta,
    unir_paginas,
)

_PERMITIDAS = re.compile(r"</?(?:br|sup|u|mark)>")
_VALLA_EN_CONTEXTO = re.compile(r"^[ \t]*(?:(?:>|[-*+]|\d{1,9}[.)])[ \t]*)*(?:`{3}|~{3})")
_MACROS = re.compile(
    r"(?<!\\)\\(?:href|url|require|class|cssId|style|csname|html[A-Za-z]*)(?![A-Za-z])"
)


def _sin_escapar(texto: str, caracteres: str) -> list[int]:
    """Posiciones de los `caracteres` que no van escapados por una barra (con la paridad de las
    barras: `\\\\[` está sin escapar). Independiente de la implementación."""
    encontrados = []
    indice = 0
    while indice < len(texto):
        if texto[indice] == "\\":
            indice += 2
            continue
        if texto[indice] in caracteres:
            encontrados.append(indice)
        indice += 1
    return encontrados


def _consultas_de_dataview(texto: str) -> list[int]:
    """Acentos graves sin escapar, o una serie sin escapar, seguidos de `=` o `$=`."""
    encontrados = []
    for indice in _sin_escapar(texto, "`"):
        resto = texto[indice + 1 :].lstrip("`").lstrip()
        if resto.startswith(("=", "$=")):
            encontrados.append(indice)
    return encontrados


def _nada_activo(limpio: str) -> None:
    """El oráculo: fuera de los bloques de código no queda nada que enlace, cargue o ejecute."""
    bloques = _bloques(limpio)
    fuera = "\n".join(bloque for es_codigo, bloque in bloques if not es_codigo)
    assert _sin_escapar(fuera, "[]") == [], limpio
    assert "<" not in _PERMITIDAS.sub("", fuera), limpio
    assert _consultas_de_dataview(fuera) == [], limpio
    assert _MACROS.search(fuera) is None, limpio
    for linea in fuera.split("\n"):
        assert _VALLA_EN_CONTEXTO.match(linea) is None, limpio
    for es_codigo, bloque in bloques:
        if es_codigo:
            apertura = re.fullmatch(r"(`{3,}|~{3,})(.*)", bloque.split("\n")[0])
            assert apertura is not None and apertura.group(2) == "", limpio
    assert not re.match(r"-{3,}[ \t]*(\n|$)", limpio), limpio


# --- Lo que no es una respuesta -----------------------------------------------------------------


@pytest.mark.parametrize("valor", [None, 7, b"# bytes", ["# lista"], {"texto": "x"}])
def test_lo_que_no_es_texto_no_vale(valor: object) -> None:
    with pytest.raises(ErrorIA) as error:
        limpiar_respuesta(valor)
    assert error.value.codigo == "ia-respuesta-no-valida"


@pytest.mark.parametrize("texto", ["", "   ", "\n\n\n", "\r\n\t\r\n"])
def test_una_respuesta_vacia_es_una_pagina_sin_texto(texto: str) -> None:
    assert limpiar_respuesta(texto) == ""


def test_el_texto_normal_no_cambia() -> None:
    texto = "# Título\n\nUn párrafo con **negrita**, *cursiva* y `código`.\n\n- uno\n- dos"
    assert limpiar_respuesta(texto) == texto


# --- Saltos de línea y caracteres de control ----------------------------------------------------


def test_normaliza_los_saltos_de_linea() -> None:
    assert limpiar_respuesta("a\r\nb\rc\u2028d\u2029e") == "a\nb\nc\nd\ne"


def test_quita_caracteres_de_control_y_bom() -> None:
    assert limpiar_respuesta("\ufeffa\x00b\x07c\x1bd\x7fe\x85f\x9fg") == "abcdefg"


def test_quita_los_controles_bidireccionales() -> None:
    bidi = "".join(chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))
    assert limpiar_respuesta(f"a{bidi}b") == "ab"
    # Los marcadores normales de dirección (que no cambian el orden del texto) se dejan.
    assert limpiar_respuesta("a\u200eb") == "a\u200eb"


def test_conserva_tabuladores_y_saltos() -> None:
    assert limpiar_respuesta("a\tb\nc") == "a\tb\nc"


def test_junta_las_lineas_en_blanco_y_quita_espacios_finales() -> None:
    assert limpiar_respuesta("\n\n\na   \n\n\n\n\nb\t\n\n") == "a\n\nb"


def test_los_espacios_y_las_lineas_en_blanco_de_un_bloque_de_codigo_no_se_tocan() -> None:
    texto = "Antes   \n\n\n```\n  a   \n\n\n\nb\t \n```\n\n\n\nDespués"
    assert limpiar_respuesta(texto) == "Antes\n\n```\n  a   \n\n\n\nb\t \n```\n\nDespués"


# --- Razonamiento -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "<think>Primero miro la tabla…</think>\n# Hola",
        "  <THINK>\nrazono\n</THINK>\n\n# Hola",
        "<thinking>x</thinking># Hola",
        "<think>a</think><think>b</think># Hola",
        "<think></think># Hola",
        "<think>x</think>\n\n<think>y</think>\n# Hola",
        # Sin apertura: el modelo ya venía razonando.
        "Razono sin abrir…\n</think>\n# Hola",
        "razono</THINK >\n# Hola",
    ],
)
def test_quita_el_razonamiento(texto: str) -> None:
    assert limpiar_respuesta(texto) == "# Hola"


def test_un_razonamiento_sin_cerrar_no_vale() -> None:
    with pytest.raises(ErrorIA) as error:
        limpiar_respuesta("<think>me quedé a medias")
    assert error.value.codigo == "ia-respuesta-no-valida"


def test_un_think_en_medio_no_es_razonamiento_y_se_escapa() -> None:
    assert limpiar_respuesta("# A\n<think>x</think>") == "# A\n&lt;think>x&lt;/think>"


def test_un_cierre_despues_de_una_apertura_no_corta_lo_anterior() -> None:
    assert limpiar_respuesta("Antes <think>x</think> después") == (
        "Antes &lt;think>x&lt;/think> después"
    )


# --- La valla que lo envuelve todo y la despedida -----------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "```markdown\n# Hola\n\nTexto\n```",
        "```md\n# Hola\n\nTexto\n```",
        "```Markdown\n# Hola\n\nTexto\n```",
        "```\n# Hola\n\nTexto\n```",
        "~~~markdown\n# Hola\n\nTexto\n~~~",
        "````markdown\n# Hola\n\nTexto\n````",
        "```markdown\n# Hola\n\nTexto\n```\nEspero que te sirva.",
        "```markdown\n# Hola\n\nTexto\n```\n\nLet me know if you need anything else!",
    ],
)
def test_quita_la_valla_que_envuelve_todo_y_la_despedida(texto: str) -> None:
    assert limpiar_respuesta(texto) == "# Hola\n\nTexto"


def test_no_busca_un_preambulo_y_no_borra_lineas_de_verdad() -> None:
    """La heurística del preámbulo borraba líneas legítimas sin avisar: ya no existe, y un
    preámbulo que se cuele es inofensivo."""
    for texto in (
        "Aquí tienes la página en Markdown:\n\n# Hola\n\nTexto",
        "¡Claro!\nAquí tienes la transcripción:\n\n# Hola",
        "A continuación se describen los requisitos:\n- uno",
        "Aquí está el problema: la tabla no cuadra.",
        "Vale.\nEste es el texto del vale.",
        "OK\nResultado del análisis",
        "Claro que sí, dijo el testigo.",
    ):
        assert limpiar_respuesta(texto) == texto


def test_un_preambulo_antes_de_la_valla_deja_un_bloque_de_codigo_sin_lenguaje() -> None:
    limpio = limpiar_respuesta("Aquí tienes:\n```markdown\n# Hola\n```")
    assert limpio == "Aquí tienes:\n```\n# Hola\n```"


def test_una_valla_markdown_sin_cerrar_se_quita() -> None:
    assert limpiar_respuesta("```markdown\n# Hola\nTexto cortado") == "# Hola\nTexto cortado"


def test_conserva_los_bloques_de_codigo_dentro_del_envoltorio() -> None:
    texto = "```markdown\n# Código\n\n```python\nprint(1)\n```\n\nFin\n```"
    # El lenguaje del bloque se quita (ver «Bloques de código»).
    assert limpiar_respuesta(texto) == "# Código\n\n```\nprint(1)\n```\n\nFin"


def test_dos_bloques_de_codigo_de_verdad_no_son_un_envoltorio() -> None:
    texto = "```\nuno\n```\n\nTexto entre medias\n\n```\ndos\n```"
    assert limpiar_respuesta(texto) == texto


def test_un_bloque_de_codigo_con_lenguaje_no_es_un_envoltorio() -> None:
    assert limpiar_respuesta("```python\nprint(1)\n```") == "```\nprint(1)\n```"


def test_una_nota_despues_del_texto_no_se_toca_sin_envoltorio() -> None:
    texto = "# Hola\n\nNota: esto es parte de la página."
    assert limpiar_respuesta(texto) == texto


# --- HTML: todo `<` va escapado salvo las cuatro etiquetas --------------------------------------


@pytest.mark.parametrize(
    "peligroso",
    [
        "<script>alert(1)</script>",
        "<SCRIPT SRC=//evil.example/x.js></SCRIPT>",
        "<iframe src='https://evil.example'></iframe>",
        "<img src=x onerror=alert(1)>",
        "<img src=x\nonerror=alert(1)>",
        "<img\nsrc=x\nonerror=alert(1)\n>",
        "<img\n\nsrc=x onerror=alert(1)>",
        "> <img\n> src=x\n> onerror=alert(1)>",
        "- <img\n  src=x\n  onerror=alert(1)>",
        "1. <img\n   src=x\n   onerror=alert(1)>",
        "<img alt='<' src=x onerror=alert(1)>",
        "<svg onload=alert(1)>",
        "<a href='javascript:alert(1)'>x</a>",
        "<object data=x></object>",
        "<embed src=x>",
        "<style>body{background:url(//evil.example)}</style>",
        "<link rel=stylesheet href=//evil.example/x.css>",
        "<meta http-equiv=refresh content='0;url=//evil.example'>",
        "<form action=//evil.example><input></form>",
        "<!-- comentario --><script>x</script>",
        "<?php echo 1; ?>",
        "<![CDATA[<script>x</script>]]>",
        "<div\nonclick=alert(1)>",
        "<scr<script>ipt>alert(1)</script>",
        "<details open ontoggle=alert(1)>",
        "<math><mi xlink:href=javascript:alert(1)>x</mi></math>",
        "<base href=//evil.example/>",
        "<% tp.user.x() %>",
        "<%* tR += 'x' %>",
        "<https://evil.example/x>",
        "<mailto:a@evil.example>",
        "<javascript:alert(1)>",
        "<u onclick=x>t</u>",
        "<br class=x>",
        "<sup\nstyle=x>1</sup>",
    ],
)
def test_escapa_todo_el_html_que_no_son_las_cuatro_etiquetas(peligroso: str) -> None:
    limpio = limpiar_respuesta(f"Texto {peligroso} fin")
    _nada_activo(limpio)
    assert "<script" not in limpio.lower() and "<img" not in limpio.lower()


@pytest.mark.parametrize("texto", ["a < b", "x <= 3", "1 <2", "<3 corazón", "a<", "<<", "<=>"])
def test_hasta_un_menor_que_suelto_se_escapa(texto: str) -> None:
    """Como en el modo Rápido: ningún `<` queda sin escapar. `<%` de Templater no es una
    etiqueta, y sin escapar es lo que lo activaría."""
    assert limpiar_respuesta(texto) == texto.replace("<", "&lt;")


def test_el_html_peligroso_en_una_linea_propia_tambien_se_escapa() -> None:
    limpio = limpiar_respuesta("<script>\nalert(1)\n</script>")
    assert limpio == "&lt;script>\nalert(1)\n&lt;/script>"


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("a<br>b", "a<br>b"),
        ("a<br/>b", "a<br>b"),
        ("a<BR />b", "a<br>b"),
        ("x<sup>2</sup> y <u>u</u> y <mark>m</mark>", "x<sup>2</sup> y <u>u</u> y <mark>m</mark>"),
        ("| a<br>b | c |", "| a<br>b | c |"),
        # Con atributos no es una de las cuatro: se escapa entera.
        (
            "<u onclick='alert(1)' style='x'>texto</u> fin",
            "&lt;u onclick='alert(1)' style='x'>texto</u> fin",
        ),
        ("a</br>b", "a&lt;/br>b"),
        ("a<sup/>b", "a&lt;sup/>b"),
        ("a<u />b", "a&lt;u />b"),
        ("H<sub>2</sub>O", "H&lt;sub>2&lt;/sub>O"),
        ("<b>x</b>", "&lt;b>x&lt;/b>"),
    ],
)
def test_solo_las_etiquetas_del_modo_rapido_sin_atributos_se_conservan(
    texto: str, esperado: str
) -> None:
    assert limpiar_respuesta(texto) == esperado


def test_una_etiqueta_permitida_sola_en_su_linea_se_escapa() -> None:
    # Abriría un bloque HTML que se tragaría las líneas siguientes.
    assert limpiar_respuesta("<br>\n<sup>") == "&lt;br>\n&lt;sup>"
    assert limpiar_respuesta("> <u>") == "> &lt;u>"


def test_las_entidades_ya_escritas_se_quedan_como_estan() -> None:
    assert (
        limpiar_respuesta("&lt;script&gt; &amp; &#60; &#91;") == "&lt;script&gt; &amp; &#60; &#91;"
    )


def test_las_etiquetas_permitidas_son_las_del_modo_rapido() -> None:
    """Misma lista que `rapido._ETIQUETA_PERMITIDA` (`<br>`, `<sup>`, `<u>`, `<mark>` y los
    cierres de las tres últimas) y que pinta la vista previa."""
    from navaja_api.herramientas.pdf_a_markdown import rapido

    posibles = [f"<{n}>" for n in ETIQUETAS_PERMITIDAS] + [f"</{n}>" for n in ETIQUETAS_PERMITIDAS]
    como_rapido = {t for t in posibles if rapido._ETIQUETA_PERMITIDA.fullmatch(t)}
    for etiqueta in sorted(como_rapido):
        assert limpiar_respuesta(f"a {etiqueta} b") == f"a {etiqueta} b"
    for etiqueta in sorted(set(posibles) - como_rapido):
        assert limpiar_respuesta(f"a {etiqueta} b") == f"a &lt;{etiqueta[1:]} b"
    # Y ninguna otra: no hay etiqueta que Rápido deje y esta limpieza no.
    for nombre in ("b", "i", "em", "strong", "sub", "s", "del", "ins", "small", "kbd"):
        assert nombre not in ETIQUETAS_PERMITIDAS
        assert not rapido._ETIQUETA_PERMITIDA.fullmatch(f"<{nombre}>")


# --- Corchetes: ningún enlace, imagen, definición ni enlace interno de Obsidian -----------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("[1] y [2]", "\\[1\\] y \\[2\\]"),
        ("[a][b] [c]", "\\[a\\]\\[b\\] \\[c\\]"),
        ("[[nota]]", "\\[\\[nota\\]\\]"),
        (
            "[[nota|alias]] y [[otra#cabecera]]",
            "\\[\\[nota|alias\\]\\] y \\[\\[otra#cabecera\\]\\]",
        ),
        ("![[archivo.pdf]]", "!\\[\\[archivo.pdf\\]\\]"),
        ("[[[nota]]]", "\\[\\[\\[nota\\]\\]\\]"),
        # Lo que ya va escapado se deja: otra barra lo desharía.
        ("\\[a\\]", "\\[a\\]"),
        ("\\[[nota]]", "\\[\\[nota\\]\\]"),
        # Una barra escapada delante no escapa el corchete.
        ("\\\\[a]", "\\\\\\[a\\]"),
        ("- [ ] tarea\n- [x] hecha", "- \\[ \\] tarea\n- \\[x\\] hecha"),
        ("> [!note] Título", "> \\[!note\\] Título"),
        ("[^1]: Nota al pie.\n\nTexto[^1]", "\\[^1\\]: Nota al pie.\n\nTexto\\[^1\\]"),
        ("[r]: https://ejemplo.es\n\n[r]", "\\[r\\]: https://ejemplo.es\n\n\\[r\\]"),
        (
            "![Logo][r]\n\n[r]: https://evil.example/x.png",
            "!\\[Logo\\]\\[r\\]\n\n\\[r\\]: https://evil.example/x.png",
        ),
    ],
)
def test_todos_los_corchetes_van_escapados(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "[lab\nel]: obsidian://open?vault=v\n\nver [lab\nel]",
        "> [a\nb]: file:///etc/passwd\n\n[a\nb]",
        "[a\n\nb]: javascript:alert(1)\n\n[a\n\nb]",
        "[r]: javascript:alert(1)",
        "[r]:\njavascript:alert(1)",
        "> [r]: <javascript:alert(1)>",
        "- [r]: data:text/html,x",
        '[r]: obsidian://open "titulo"',
        "> > [r]: obsidian://open",
        "- > 1. [r]: obsidian://open",
        "   [r]: obsidian://open",
        "[R\\]]: obsidian://open",
        "Texto[^1]\n\n[^1]: obsidian://open?vault=v&file=f",
        "[^1]: obsidian://open?vault=v&file=f",
    ],
)
def test_una_definicion_de_enlace_de_cualquier_forma_queda_inerte(texto: str) -> None:
    _nada_activo(limpiar_respuesta(texto))


# --- Imágenes y enlaces: a texto ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("![Logo](https://evil.example/x.png)", "Logo"),
        ("![](https://evil.example/x.png)", ""),
        ("Un ![gráfico](a.png) y otro ![b](https://e.es/b.png 'título')", "Un gráfico y otro b"),
        ("![a\\]b](x)", "a\\]b"),
        ("[![Logo](https://e.es/l.png)](https://e.es)", "Logo (https://e.es)"),
        ("![a](<https://e.es/x y.png>)", "a"),
    ],
)
def test_las_imagenes_pasan_a_ser_su_texto(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("[web](https://ejemplo.es/ruta?a=1&b=2)", "web (https://ejemplo.es/ruta?a=1&b=2)"),
        ("[web](http://ejemplo.es)", "web (http://ejemplo.es)"),
        ("[correo](mailto:a@ejemplo.es)", "correo (mailto:a@ejemplo.es)"),
        ('[con título](https://ejemplo.es "Título")', "con título (https://ejemplo.es)"),
        ("[con título](<https://ejemplo.es> 'T')", "con título (https://ejemplo.es)"),
        (
            "[paréntesis](https://es.wikipedia.org/wiki/A_(letra))",
            "paréntesis (https://es.wikipedia.org/wiki/A_(letra))",
        ),
        ("[https://ejemplo.es](https://ejemplo.es)", "https://ejemplo.es"),
        ("[](https://ejemplo.es)", "https://ejemplo.es"),
        ("[HTTPS-ish](HTTPS://EJEMPLO.es/A)", "HTTPS-ish (HTTPS://EJEMPLO.es/A)"),
        # Cualquier otro destino se pierde: solo queda el texto.
        ("[ancla](#seccion)", "ancla"),
        ("[teléfono](tel:+34600000000)", "teléfono"),
        ("[relativo](otra-pagina.md)", "relativo"),
        ("[ruta](../otra/carpeta/nota)", "ruta"),
        ("[servidor](//evil.example/x)", "servidor"),
        ("[obsidian](obsidian://open?vault=a&file=b)", "obsidian"),
        ("[pulsa](javascript:alert(1))", "pulsa"),
        ("[pulsa](JavaScript:alert(1))", "pulsa"),
        ("[pulsa]( javascript:alert(1))", "pulsa"),
        ("[pulsa](jav&#x61;script:alert(1))", "pulsa"),
        ("[pulsa](&#106;avascript:alert(1))", "pulsa"),
        ("[pulsa](javascript&colon;alert(1))", "pulsa"),
        ("[pulsa](<javascript:alert(1)>)", "pulsa"),
        ("[pulsa](vbscript:msgbox(1))", "pulsa"),
        ("[pulsa](data:text/html,x)", "pulsa"),
        ("[pulsa](file:///etc/passwd)", "pulsa"),
        ("[pulsa](\\obsidian://open)", "pulsa"),
        ("[pulsa](obs&Tab;idian://open)", "pulsa"),
        ("[pulsa](obsidian&colon;//open)", "pulsa"),
    ],
)
def test_un_enlace_pasa_a_texto_y_solo_se_ve_un_destino_web_o_de_correo(
    texto: str, esperado: str
) -> None:
    assert limpiar_respuesta(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "texto ]([x](obsidian://open?vault=v&file=f)",
        "a](x[b](obsidian://new?vault=v&content=x)",
        "[a](https://ok.es/[b](file:///etc/passwd)",
        "(](![c](u)[b](obsidian://x)",
        "[a](x (t [b](obsidian://open?vault=v) )",
        '[a](<x>"t [b](obsidian://open?vault=v)")',
        '[a](https://x.es "t\n\n[b](obsidian://open?vault=v)")',
        "[a](x 't\n\n[b](file:///etc/passwd)')",
        '[a](https://x.es "t) [b](obsidian://x)',
        "[a]([b](obsidian://x))",
        "[a](\n[b](obsidian://x)\n)",
        "[a](<x\n[b](obsidian://x)>)",
        "[a](x\\) [b](obsidian://x))",
        "[a](x\\\n[b](obsidian://x))",
        "[a](((( [b](obsidian://x)",
        "![a](x)[b](obsidian://x)",
        "![a\\](x)](obsidian://x)",
        "![[b](obsidian://x)](y)",
        "[![a](u)](obsidian://x)",
        "[![a](obsidian://x)](obsidian://y)",
        "[a](b)(c)[d](obsidian://x)",
        "[[a](b)](obsidian://x)",
        "[a]\n(obsidian://x)",
        "[a] (obsidian://x)",
        "<obsidian://open?vault=v>",
        "obsidian://open?vault=v&file=f",
    ],
)
def test_las_vias_para_colar_un_enlace_quedan_inertes(texto: str) -> None:
    limpio = limpiar_respuesta(texto)
    _nada_activo(limpio)
    # Y de un enlace al texto no queda ningún destino dentro de paréntesis tras un `]`.
    assert not re.search(r"(?<!\\)\]\(", limpio), limpio


def test_un_enlace_con_texto_con_html_no_deja_etiquetas() -> None:
    for texto in (
        "![<img src=x onerror=1>](u)",
        "![a](<u>)<img src=x onerror=1>",
        "<![a](u)img src=x onerror=1>",
        "<![](u)script>alert(1)</script>",
        "[<script>](x)",
        '[a](https://x.es "<script>")',
    ):
        limpio = limpiar_respuesta(texto)
        _nada_activo(limpio)
        assert "<script" not in limpio and "<img" not in limpio, (texto, limpio)


# --- Bloques de código --------------------------------------------------------------------------


def test_dentro_de_un_bloque_de_codigo_no_se_toca_nada() -> None:
    texto = (
        "Ejemplo:\n\n```\n<script>alert(1)</script>\n![x](https://e.example/x.png)\n"
        "[[nota]] `= 1` $\\href{x}{y}$ \n```"
    )
    assert limpiar_respuesta(texto) == texto


def test_un_bloque_sin_cerrar_se_cierra() -> None:
    assert limpiar_respuesta("Texto\n```\nprint(1)") == "Texto\n```\nprint(1)\n```"
    assert limpiar_respuesta("Texto\n~~~~\nx") == "Texto\n~~~~\nx\n~~~~"


def test_una_valla_sangrada_no_cuenta_como_codigo_y_se_escapa() -> None:
    # Si contara solo aquí, el ``` de la columna 0 abriría otro bloque y el <img> de
    # después quedaría sin escapar para quien lo pinte.
    limpio = limpiar_respuesta("  ```\n<x>\n```\n<img src=x onerror=alert(1)>")
    assert limpio.startswith("  \\```\n&lt;x>\n```")
    # El <img> queda dentro de un bloque de código que se cierra al final: no se ejecuta.
    assert limpio.endswith("```")


@pytest.mark.parametrize(
    "linea", ["    ```", "\t```", "> ```", "- ```", "1. ```", "> - ```", "  ~~~"]
)
def test_las_vallas_fuera_de_la_columna_0_se_escapan(linea: str) -> None:
    limpio = limpiar_respuesta(f"{linea}dataviewjs\n<script>x</script>")
    assert "\\" in limpio.split("\n")[0]
    assert "&lt;script>" in limpio
    _nada_activo(limpio)


def test_una_valla_con_comilla_en_la_info_no_abre_bloque() -> None:
    limpio = limpiar_respuesta("``` a`b\n<script>x</script>")
    assert "&lt;script>" in limpio


@pytest.mark.parametrize(
    ("apertura", "esperada"),
    [
        ("```python", "```"),
        ("```dataviewjs", "```"),
        ("```dataview", "```"),
        ("````  tasks extra  ", "````"),
        ("~~~query", "~~~"),
        ("```ad-note title: x", "```"),
        ("```", "```"),
    ],
)
def test_un_bloque_de_codigo_pierde_el_lenguaje(apertura: str, esperada: str) -> None:
    """Obsidian ejecuta los bloques `dataviewjs` y otros complementos leen los suyos por el
    lenguaje: el modo Rápido tampoco lo escribe nunca."""
    valla = esperada[0] * len(esperada)
    limpio = limpiar_respuesta(f"Antes\n\n{apertura}\ncodigo\n{valla}\n\nDespués")
    assert limpio == f"Antes\n\n{esperada}\ncodigo\n{valla}\n\nDespués"


def test_un_bloque_sin_cerrar_tambien_pierde_el_lenguaje() -> None:
    assert limpiar_respuesta("```dataviewjs\ndv.view('x')") == "```\ndv.view('x')\n```"


@pytest.mark.parametrize(
    "texto",
    [
        "![```dataviewjs](x)\ndv.view('x')\n```",
        "![~~~query](x)\nTABLE x",
        "Antes\n\n![````dataviewjs  ](https://e.example/x.png)\ndv.x",
        "[```dataviewjs](obsidian://x)\ndv.x",
        "![```](x)\n```\n<script>alert(1)</script>\n```",
        "![~~~](x)\n```\n<script>alert(1)</script>\n```\n~~~",
        "> ![```dataviewjs](x)\n> dv.x",
        "- ![```dataviewjs](x)\n  dv.x",
    ],
)
def test_el_texto_de_una_imagen_no_puede_abrir_un_bloque_con_lenguaje(texto: str) -> None:
    """La valla que nace al cambiar la imagen por su texto se mira después del cambio: la
    limpieza se repite sobre el resultado hasta que no cambie."""
    limpio = limpiar_respuesta(texto)
    _nada_activo(limpio)


@pytest.mark.parametrize(
    "texto",
    [
        "```\n<script>x</script>\n```\n<img src=x onerror=1>",
        "````\n```\n<script>x</script>\n```\n````\n<img src=x>",
        "```\ncodigo\n   ```\n<img src=x onerror=1>",
        "~~~\n```\n<x>\n~~~\n<img src=x>",
        "```\ncodigo\n    ```\n<img src=x>",
        "```\ncodigo\n\t```\n<img src=x>",
    ],
)
def test_lo_que_es_codigo_para_la_limpieza_lo_es_para_commonmark(texto: str) -> None:
    limpio = limpiar_respuesta(texto)
    _nada_activo(limpio)
    assert "<img" not in limpio


def test_el_html_tras_una_etiqueta_sola_y_una_valla_no_escapa() -> None:
    # Sin escapar el <br>, abriría un bloque HTML que se tragaría la valla y el <script>.
    limpio = limpiar_respuesta("<br>\n```\n<script>alert(1)</script>")
    assert limpio.startswith("&lt;br>\n```")
    assert limpio.endswith("```")


def test_el_codigo_en_linea_tambien_se_escapa() -> None:
    # El precio de no depender de cómo empareje los acentos quien lo pinte.
    assert limpiar_respuesta("Usa `<div>` y `a[0]` aquí") == "Usa `&lt;div>` y `a\\[0\\]` aquí"


# --- Dataview -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("`= this.file.name`", "\\`= this.file.name`"),
        ("`$= dv.pages().length`", "\\`$= dv.pages().length`"),
        ("`  = x`", "\\`  = x`"),
        ("`\n= x`", "\\`\n= x`"),
        ("``= x``", "\\`\\`= x``"),
        ("``  $= x ``", "\\`\\`  $= x ``"),
        # Un acento ya escapado no se vuelve a escapar: `\\`` sería una barra y un acento activo.
        ("\\`= x`", "\\`= x`"),
        ("\\\\`= x`", "\\\\\\`= x`"),
        # Código en línea normal: no se toca.
        ("Usa `x` y ``y`` y `a = b`", "Usa `x` y ``y`` y `a = b`"),
    ],
)
def test_el_codigo_en_linea_de_dataview_se_escapa(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


def test_ningun_acento_grave_abre_codigo_que_empiece_por_igual() -> None:
    """Sin importar cómo empareje los acentos quien lo pinte: ninguna serie de acentos sin
    escapar va seguida de `=` o `$=`."""
    for texto in (
        "`a` `= b` `c`",
        "`a`= b`",
        "`x\\` `= b`",
        "``a` `= b` ``",
        "`a`\n`$= x`",
        "uno `\n\n= x`",
        "- `= x`\n> `$= y`",
    ):
        assert _consultas_de_dataview(limpiar_respuesta(texto)) == [], texto


# --- Fórmulas -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("$x<y$", "$x\\lt y$"),
        ("$a < b$", "$a \\lt b$"),
        ("$x<y$ y a<b", "$x\\lt y$ y a&lt;b"),
        ("$$\nx<y\n$$", "$$\nx\\lt y\n$$"),
        ("$$x<y$$", "$$x\\lt y$$"),
        ("$a[0]$ y $b[1]$", "$a\\lbrack0\\rbrack$ y $b\\lbrack1\\rbrack$"),
        ("$\\left[a,b\\right]$", "$\\left\\lbrack a,b\\right\\rbrack$"),
        ("$a\\<b$", "$a\\lt b$"),
        ("$a\\[b\\]$", "$a\\lbrack b\\rbrack$"),
        # Un dólar escapado no abre una fórmula.
        ("cuesta \\$5 y a<b", "cuesta \\$5 y a&lt;b"),
        # Sin cierre en la misma línea, la fórmula en línea se acaba con la línea.
        ("$abc\nx<y", "$abc\nx&lt;y"),
        # Un `$$` sin pareja no abre nada.
        ("$$ x<y", "$$ x&lt;y"),
    ],
)
def test_dentro_de_una_formula_el_menor_que_y_los_corchetes_van_con_macros(
    texto: str, esperado: str
) -> None:
    assert limpiar_respuesta(texto) == esperado


@pytest.mark.parametrize(
    "formula",
    [
        "$\\href{obsidian://x}{y}$",
        "$\\url{https://evil.example}$",
        "$\\require{HTML}\\class{a}{b}$",
        "$\\cssId{x}{y}$",
        "$\\style{color:red}{x}$",
        "$\\htmlClass{a}{b}\\htmlId{c}{d}\\htmlStyle{e}{f}\\htmlData{g}{h}$",
        "$\\csname href\\endcsname{obsidian://x}{y}$",
        "$\\def\\a{\\hr}\\newcommand{\\b}{x}\\let\\c\\d$",
        "$$\n\\href{obsidian://x}{y}\n$$",
        # Sin saber que es una fórmula, la macro tampoco queda.
        "texto \\href{obsidian://x}{y} y \\url{z}",
        # Tras una barra doble (salto de línea), la macro sí es una macro.
        "$a\\\\\\href{obsidian://x}{y}$",
    ],
)
def test_las_macros_de_mathjax_peligrosas_pierden_la_barra(formula: str) -> None:
    limpio = limpiar_respuesta(formula)
    _nada_activo(limpio)
    assert not re.search(r"(?<!\\)\\(href|url|require|class|cssId|style|csname|html)", limpio)


def test_las_macros_que_se_llaman_casi_igual_no_se_tocan() -> None:
    texto = "$\\displaystyle \\textstyle \\scriptstyle \\leq \\deg \\hline \\classical$"
    assert limpiar_respuesta(texto) == texto


# --- Propiedades de Obsidian y marcas -----------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "---\ntitle: x\n---\n# T",
        "---",
        "----\nx",
        "---  \nx",
        "\n\n---\ntags: [a]\n---\nTexto",
        "\ufeff---\na: b\n---",
        "\u2028---\na: b",
        "\r---\r",
        " \n---\n",
    ],
)
def test_una_pagina_que_empieza_por_tres_guiones_no_abre_propiedades(texto: str) -> None:
    limpio = limpiar_respuesta(texto)
    assert limpio.startswith("\\-")
    assert not re.match(r"-{3,}[ \t]*(\n|$)", limpio)


@pytest.mark.parametrize(
    "texto", ["Texto\n---\nx", "# T\n\n---", "--- no es una línea sola", "-- x"]
)
def test_los_tres_guiones_que_no_estan_al_principio_se_dejan(texto: str) -> None:
    assert limpiar_respuesta(texto) == texto


def test_la_pagina_que_sigue_a_una_pagina_con_tres_guiones_no_abre_propiedades() -> None:
    primera = limpiar_respuesta("Texto")
    segunda = limpiar_respuesta("---\ntitle: x\n---")
    assert unir_paginas([primera, segunda]).startswith("Texto")
    assert unir_paginas([limpiar_respuesta("   "), segunda]).startswith("\\---")


def test_los_no_caracteres_de_unicode_se_quitan() -> None:
    from navaja_api.herramientas.pdf_a_markdown import rapido

    marcas = "".join(rapido._MARCAS) + "".join(chr(c) for c in (0xFDD0, 0xFDEF, 0xFFFE))
    assert limpiar_respuesta(f"{marcas}a{marcas}b{marcas}") == "ab"


# --- La salida, con un oráculo sencillo ---------------------------------------------------------

HOSTILES = (
    "![x](https://evil.example/p.png)\n[[Nota]] ![[secreto.md]]\n<img src=x onerror=1>",
    "---\nbanner: https://evil.example\n---\n```dataviewjs\ndv.view('x')\n```\n`$= 1` `= 2`",
    "[a](obsidian://open?vault=x) [b](javascript:1) [c](file:///x) [d](../nota) <b>x</b>",
    "<think>x</think><script>1</script> <!-- c --> <? x ?> <![CDATA[x]]>",
    "```dataview\nTABLE x\n```\n  ```\n> ~~~tasks\n- ```query",
    "<% tp.x %> $x<y$ $\\href{obsidian://x}{y}$ $$\n\\url{x}\n$$",
    "![```dataviewjs](x)\ndv.x\n```\n<script>1</script>",
    "[^1]: obsidian://open?vault=v\n\ntexto[^1] [a]: file:///x\n\n[a]",
    "texto ]([x](obsidian://open) [a](https://ok.es/[b](file:///etc/passwd)",
    "> ```dataviewjs\n> dv.x\n> ```\n1. ```query\n   x\n   ```\n    ```dataview",
    "\\[[nota]] \\\\[[nota]] \\\\\\[[nota]] ![\\[a](b)",
    "`a`\n`= b`\n``\n= c``\n`\\`= d`",
)


@pytest.mark.parametrize("texto", HOSTILES)
def test_la_salida_no_tiene_nada_activo_fuera_de_los_bloques_de_codigo(texto: str) -> None:
    """Ningún `[`, `]` ni `<` sin escapar fuera del código (salvo las cuatro etiquetas), ninguna
    consulta de Dataview, ninguna macro de MathJax peligrosa, ninguna valla con lenguaje, y la
    página no empieza por `---`. Las vallas y los corchetes con barras delante cuentan por su
    paridad."""
    _nada_activo(limpiar_respuesta(texto))


@pytest.mark.parametrize("texto", HOSTILES)
def test_limpiar_dos_veces_da_lo_mismo(texto: str) -> None:
    una = limpiar_respuesta(texto)
    assert limpiar_respuesta(una) == una


def test_el_texto_normal_de_una_pagina_se_limpia_igual_dos_veces() -> None:
    pagina = "# Título\n\nUn párrafo con **negrita** y `código` y $x^2$.\n\n- uno\n- dos\n"
    assert limpiar_respuesta(limpiar_respuesta(pagina)) == limpiar_respuesta(pagina)


# --- Tiempo lineal ------------------------------------------------------------------------------


def _tiempo(texto: str, caracteres: int) -> float:
    inicio = time.perf_counter()
    limpiar_respuesta(texto, caracteres_maximos=caracteres)
    return time.perf_counter() - inicio


@pytest.mark.parametrize(
    "ataque",
    [
        "\\",
        "![",
        "![](",
        "![[",
        "](x (",
        "<",
        "`",
        "$",
        "$$",
        "[",
        "\\[",
        "[a](",
        "`=",
        "<br>",
        "[a](b) ",
        "![a](b) ",
        "\\`",
        "\n",
        " \n",
        "> ",
        "- ",
        "```\n",
        "$a ",
        "\\href",
    ],
)
def test_una_respuesta_hostil_del_tamano_del_tope_se_limpia_en_poco_tiempo(ataque: str) -> None:
    """Sin coste cuadrático: las expresiones regulares retienen el GIL y durante ese rato la API
    entera deja de responder. 30 000 caracteres de cada ataque, con un tope holgado (en esta
    máquina, unos 0,02 s)."""
    texto = (ataque * 30_000)[:30_000]
    assert _tiempo(texto, 30_000) < 1


def test_el_texto_normal_de_una_pagina_entera_se_limpia_en_muy_poco_tiempo() -> None:
    pagina = (
        "# Título\n\nUn párrafo con **negrita**, [un enlace](https://e.es) y `código`.\n" * 400
    )[:CARACTERES_MAXIMOS_POR_PAGINA]
    assert _tiempo(pagina, CARACTERES_MAXIMOS_POR_PAGINA) < 1


# --- Tope de longitud ---------------------------------------------------------------------------


def test_recorta_por_lineas_al_tope() -> None:
    texto = "\n".join(f"línea {numero}" for numero in range(10_000))
    limpio = limpiar_respuesta(texto)
    assert len(limpio) <= CARACTERES_MAXIMOS_POR_PAGINA
    assert limpio.split("\n")[-1].startswith("línea ")


def test_recorta_una_linea_enorme() -> None:
    assert len(limpiar_respuesta("a" * 100_000)) == CARACTERES_MAXIMOS_POR_PAGINA


def test_el_escape_no_hace_pasar_del_tope() -> None:
    limpio = limpiar_respuesta("<x" * 20_000, caracteres_maximos=1000)
    assert len(limpio) <= 1000


def test_el_recorte_cierra_el_bloque_que_deja_abierto() -> None:
    texto = "```python\n" + "x = 1\n" * 1000 + "```\n<script>"
    limpio = limpiar_respuesta(texto, caracteres_maximos=200)
    assert limpio.endswith("\n```")
    assert "<script>" not in limpio


@pytest.mark.parametrize("tope", [0, -1])
def test_un_tope_no_valido_es_un_error_de_programacion(tope: int) -> None:
    with pytest.raises(ValueError):
        limpiar_respuesta("x", caracteres_maximos=tope)


# --- Unir páginas -------------------------------------------------------------------------------


def test_une_las_paginas_y_salta_las_vacias() -> None:
    assert unir_paginas(["# Uno", "", "  ", "Dos"]) == "# Uno\n\nDos\n"
    assert unir_paginas([]) == ""


def test_una_pagina_no_puede_meter_a_la_siguiente_en_un_bloque_de_codigo() -> None:
    primera = limpiar_respuesta("Texto\n```\ncódigo sin cerrar")
    segunda = limpiar_respuesta("<script>alert(1)</script>")
    documento = unir_paginas([primera, segunda])
    assert documento == "Texto\n```\ncódigo sin cerrar\n```\n\n&lt;script>alert(1)&lt;/script>\n"
