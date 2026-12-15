"""Limpieza de la respuesta del modelo: entrada no confiable, casos raros incluidos."""

import re

import pytest

from navaja_api.ia.errores import ErrorIA
from navaja_api.ia.limpieza import (
    CARACTERES_MAXIMOS_POR_PAGINA,
    ETIQUETAS_PERMITIDAS,
    _bloques,
    limpiar_respuesta,
    unir_paginas,
)

# --- Lo que no es una respuesta ------------------------------------------------------------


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


# --- Saltos de línea y caracteres de control -----------------------------------------------


def test_normaliza_los_saltos_de_linea() -> None:
    assert limpiar_respuesta("a\r\nb\rc\u2028d\u2029e") == "a\nb\nc\nd\ne"


def test_quita_caracteres_de_control_y_bom() -> None:
    assert limpiar_respuesta("\ufeffa\x00b\x07c\x1bd\x7fe\x85f\x9fg") == "abcdefg"


def test_conserva_tabuladores_y_saltos() -> None:
    assert limpiar_respuesta("a\tb\nc") == "a\tb\nc"


def test_junta_las_lineas_en_blanco_y_quita_espacios_finales() -> None:
    assert limpiar_respuesta("\n\n\na   \n\n\n\n\nb\t\n\n") == "a\n\nb"


# --- Razonamiento ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "<think>Primero miro la tabla…</think>\n# Hola",
        "  <THINK>\nrazono\n</THINK>\n\n# Hola",
        "<thinking>x</thinking># Hola",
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


# --- Preámbulo, valla que lo envuelve todo y despedida -------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "```markdown\n# Hola\n\nTexto\n```",
        "```md\n# Hola\n\nTexto\n```",
        "```Markdown\n# Hola\n\nTexto\n```",
        "```\n# Hola\n\nTexto\n```",
        "~~~markdown\n# Hola\n\nTexto\n~~~",
        "````markdown\n# Hola\n\nTexto\n````",
        "Aquí tienes la página en Markdown:\n\n# Hola\n\nTexto",
        "Aquí está el contenido de la página:\n```markdown\n# Hola\n\nTexto\n```",
        "¡Claro!\nAquí tienes la transcripción:\n\n# Hola\n\nTexto",
        "Here is the Markdown for the page:\n\n```markdown\n# Hola\n\nTexto\n```",
        "Sure! Here's the converted text.\n# Hola\n\nTexto",
        "A continuación, el contenido de la página en Markdown:\n# Hola\n\nTexto",
        "```markdown\n# Hola\n\nTexto\n```\nEspero que te sirva.",
        "```markdown\n# Hola\n\nTexto\n```\n\nLet me know if you need anything else!",
    ],
)
def test_quita_preambulo_valla_y_despedida(texto: str) -> None:
    assert limpiar_respuesta(texto) == "# Hola\n\nTexto"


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


@pytest.mark.parametrize(
    "texto",
    [
        # Frases normales al principio de una página: no son preámbulo.
        "A continuación se describen los requisitos:\n- uno",
        "Aquí está el problema: la tabla no cuadra.",
        "Vale.\nEste es el texto del vale.",
        "OK\nResultado del análisis",
        "Claro que sí, dijo el testigo.",
    ],
)
def test_no_confunde_frases_de_la_pagina_con_un_preambulo(texto: str) -> None:
    assert limpiar_respuesta(texto) == texto


def test_una_nota_despues_del_texto_no_se_toca_sin_envoltorio() -> None:
    texto = "# Hola\n\nNota: esto es parte de la página."
    assert limpiar_respuesta(texto) == texto


# --- HTML -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "peligroso",
    [
        "<script>alert(1)</script>",
        "<SCRIPT SRC=//evil.example/x.js></SCRIPT>",
        "<iframe src='https://evil.example'></iframe>",
        "<img src=x onerror=alert(1)>",
        "<img src=x\nonerror=alert(1)>",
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
    ],
)
def test_escapa_el_html_peligroso(peligroso: str) -> None:
    limpio = limpiar_respuesta(f"Texto {peligroso} fin")
    # Ningún `<` que pueda abrir HTML, salvo las etiquetas permitidas sin atributos.
    sin_permitidas = re.sub(r"</?(?:br|sup|u|mark)>", "", limpio)
    assert re.search(r"<[A-Za-z/!?]", sin_permitidas) is None, limpio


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
        ("<u onclick='alert(1)' style='x'>texto</u> fin", "<u>texto</u> fin"),
        ("| a<br>b | c |", "| a<br>b | c |"),
    ],
)
def test_conserva_unas_pocas_etiquetas_de_formato_sin_atributos(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


def test_una_etiqueta_permitida_sola_en_su_linea_se_escapa() -> None:
    # Abriría un bloque HTML que se tragaría las líneas siguientes.
    assert limpiar_respuesta("<br>\n<sup>") == "&lt;br>\n&lt;sup>"
    assert limpiar_respuesta("> <u>") == "> &lt;u>"


@pytest.mark.parametrize(
    "texto",
    ["a < b", "x <= 3", "1 <2", "<3 corazón", "a<", "<<", "<- flecha", "< >", "<=>"],
)
def test_un_menor_que_que_no_abre_html_no_se_toca(texto: str) -> None:
    assert limpiar_respuesta(texto) == texto


def test_los_autoenlaces_web_se_conservan_y_los_demas_se_escapan() -> None:
    texto = "<https://ejemplo.es/a> <mailto:a@b.es> <javascript:alert(1)> <data:text/html,x>"
    assert limpiar_respuesta(texto) == (
        "<https://ejemplo.es/a> <mailto:a@b.es> &lt;javascript:alert(1)> &lt;data:text/html,x>"
    )


def test_las_entidades_ya_escapadas_se_quedan_como_estan() -> None:
    assert limpiar_respuesta("&lt;script&gt; &amp;") == "&lt;script&gt; &amp;"


# --- Imágenes -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("![Logo](https://evil.example/x.png)", "Logo"),
        ("Antes ![](http://evil.example/x.png) después", "Antes  después"),
        ("![Logo](//evil.example/x.png)", "Logo"),
        ("![Logo](data:image/svg+xml;base64,AAAA)", "Logo"),
        ("![Logo](imagen.png)", "Logo"),
        ('![Logo](https://evil.example/x.png "título")', "Logo"),
        ("![Logo](<https://evil.example/x y.png>)", "Logo"),
        ("![a [b] c](https://evil.example/x.png)", "a [b] c"),
        ("![Logo](https://evil.example/x(1).png)", "Logo"),
        ("![Logo](\nhttps://evil.example/x.png\n)", "Logo"),
    ],
)
def test_las_imagenes_pasan_a_ser_su_texto(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        # Por referencia: la definición podría estar en otra página. Queda como enlace.
        (
            "![Logo][r]\n\n[r]: https://evil.example/x.png",
            "\\![Logo][r]\n\n[r]: https://evil.example/x.png",
        ),
        ("![Logo]", "\\![Logo]"),
        ("![[imagen.png]]", "\\!\\[\\[imagen.png]]"),
        # Una imagen mal formada tampoco puede quedar como imagen.
        ("![Logo](https://evil.example/x.png", "\\![Logo](https://evil.example/x.png"),
    ],
)
def test_cualquier_otra_imagen_se_escapa(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


def test_una_exclamacion_ya_escapada_no_se_toca() -> None:
    assert limpiar_respuesta(r"\![no es imagen](#x)") == r"\![no es imagen](#x)"


def test_tras_una_barra_escapada_si_hay_imagen() -> None:
    assert limpiar_respuesta(r"\\![si](https://evil.example/x.png)") == r"\\si"


def test_una_imagen_dentro_del_texto_de_otra_tampoco_queda() -> None:
    limpio = limpiar_respuesta("![a ![b](https://e.example/1.png)](https://e.example/2.png)")
    assert "![" not in limpio.replace("\\![", "")
    assert "e.example/1.png" not in limpio or "\\![b]" in limpio


def test_ninguna_imagen_remota_en_la_salida() -> None:
    texto = (
        "![a](https://e.example/1.png) ![b][r] ![c] <img src=https://e.example/2.png> "
        "![d](https://e.example/3.png 'x') !\n[e](https://e.example/4.png)\n[r]: https://e.example/5.png"
    )
    limpio = limpiar_respuesta(texto)
    assert re.search(r"(?<!\\)!\[", limpio) is None
    assert re.search(r"<img", limpio, re.IGNORECASE) is None


# --- Enlaces --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "destino",
    [
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        " javascript:alert(1)",
        "jav&#x61;script:alert(1)",
        "&#106;avascript:alert(1)",
        "javascript&colon;alert(1)",
        "<javascript:alert(1)>",
        "vbscript:msgbox(1)",
        "data:text/html,<script>x</script>",
        "file:///etc/passwd",
        "\njavascript:alert(1)",
    ],
)
def test_los_enlaces_con_esquemas_peligrosos_van_a_almohadilla(destino: str) -> None:
    limpio = limpiar_respuesta(f"[pulsa]({destino})")
    assert re.fullmatch(r"\[pulsa\]\(\s*#\)", limpio), limpio


@pytest.mark.parametrize(
    "texto",
    [
        # Un tabulador corta el destino: para CommonMark ya no es un enlace.
        "[pulsa](java\tscript:alert(1))",
    ],
)
def test_lo_que_no_llega_a_ser_un_enlace_peligroso_no_se_toca(texto: str) -> None:
    assert limpiar_respuesta(texto) == texto


@pytest.mark.parametrize(
    "destino",
    [
        "otra-pagina.md",
        "../otra/carpeta/nota",
        "/herramientas/unir",
        "//evil.example/x",
        "\\\\evil.example\\x",
        # `\s` no es un escape: la barra se queda y `java\script` no es un esquema, sino una ruta.
        "java\\script:alert(1)",
        "obsidian://open?vault=a&file=b",
        "www.ejemplo.es",
    ],
)
def test_un_enlace_a_una_ruta_va_a_almohadilla(destino: str) -> None:
    """El modo Rápido no escribe ningún enlace y la vista previa solo pinta http y https: una
    ruta (de otra nota, de otro servidor) no tiene sentido en un PDF convertido."""
    limpio = limpiar_respuesta(f"[pulsa]({destino})")
    assert re.fullmatch(r"\[pulsa\]\(#\)", limpio), limpio
    assert limpiar_respuesta(f"[r]: {destino}") == "[r]: #"


@pytest.mark.parametrize(
    "texto",
    [
        "[web](https://ejemplo.es/ruta?a=1&b=2)",
        "[web](http://ejemplo.es)",
        "[correo](mailto:a@ejemplo.es)",
        "[teléfono](tel:+34600000000)",
        "[ancla](#seccion)",
        '[con título](https://ejemplo.es "Título")',
        "[a [b] c](https://ejemplo.es)",
        "[paréntesis](https://es.wikipedia.org/wiki/A_(letra))",
    ],
)
def test_los_enlaces_normales_no_cambian(texto: str) -> None:
    assert limpiar_respuesta(texto) == texto


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("[r]: javascript:alert(1)", "[r]: #"),
        ("[r]:\njavascript:alert(1)", "[r]:\n#"),
        ("> [r]: <javascript:alert(1)>", "> [r]: #"),
        ("- [r]: data:text/html,x", "- [r]: #"),
        ("[r]: https://ejemplo.es", "[r]: https://ejemplo.es"),
        # Las notas al pie no son enlaces: su texto no se toca.
        ("[^1]: Nota: véase la página 3.", "[^1]: Nota: véase la página 3."),
    ],
)
def test_las_definiciones_de_enlaces_tambien_se_revisan(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


# --- Bloques de código ----------------------------------------------------------------------


def test_dentro_de_un_bloque_de_codigo_no_se_toca_nada() -> None:
    texto = (
        "Ejemplo:\n\n```\n<script>alert(1)</script>\n![x](https://e.example/x.png)\n"
        "[[nota]] `= 1`\n```"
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
    limpio = limpiar_respuesta(f"{linea}\n<script>x</script>")
    assert "\\" in limpio.split("\n")[0]
    assert "&lt;script>" in limpio


def test_una_valla_con_comilla_en_la_info_no_abre_bloque() -> None:
    limpio = limpiar_respuesta("``` a`b\n<script>x</script>")
    assert "&lt;script>" in limpio


def test_el_html_tras_una_etiqueta_sola_y_una_valla_no_escapa() -> None:
    # Sin escapar el <br>, abriría un bloque HTML que se tragaría la valla y el <script>.
    limpio = limpiar_respuesta("<br>\n```\n<script>alert(1)</script>")
    assert limpio.startswith("&lt;br>\n```")
    assert limpio.endswith("```")


def test_el_codigo_en_linea_tambien_se_escapa() -> None:
    # El precio de no depender de cómo empareja las comillas quien lo pinte.
    assert limpiar_respuesta("Usa `<div>` aquí") == "Usa `&lt;div>` aquí"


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


# --- Lo que Obsidian enlaza o ejecuta -----------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("[[nota]]", "\\[\\[nota]]"),
        ("[[nota|alias]] y [[otra#cabecera]]", "\\[\\[nota|alias]] y \\[\\[otra#cabecera]]"),
        ("![[archivo.pdf]]", "\\!\\[\\[archivo.pdf]]"),
        ("[[[nota]]]", "\\[\\[\\[nota]]]"),
        # Con el primer corchete ya escapado, el segundo también.
        ("\\[[nota]]", "\\[\\[nota]]"),
        ("\\\\[[nota]]", "\\\\\\[\\[nota]]"),
        # Un corchete suelto no es un enlace de Obsidian ni se toca.
        ("[1] y [2]", "[1] y [2]"),
        ("[a][b] [c]", "[a][b] [c]"),
    ],
)
def test_los_enlaces_internos_de_obsidian_se_escapan(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


def test_no_queda_ningun_par_de_corchetes_sin_escapar() -> None:
    for texto in ("[[a]]", "![[a]]", "x[[a]]y", "[[[[a]]]]", "\\[[a]]", "[[a]](https://e.es)"):
        limpio = limpiar_respuesta(texto)
        # `[[` sin una barra de escape (impar) delante del primero ni del segundo.
        assert re.search(r"(?<!\\)(?:\\\\)*\[\[", limpio) is None, (texto, limpio)
        assert re.search(r"\[(?<!\\\[)\[", limpio) is None, (texto, limpio)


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
    textos = (
        "`a` `= b` `c`",
        "`a`= b`",
        "`x\\` `= b`",
        "``a` `= b` ``",
        "`a`\n`$= x`",
        "uno `\n\n= x`",
    )
    for texto in textos:
        limpio = limpiar_respuesta(texto)
        assert re.search(r"(?<!\\)(?:\\\\)*`\s*\$?=", limpio) is None, (texto, limpio)


@pytest.mark.parametrize(
    "texto",
    ["---\ntitle: x\n---\n# T", "---", "----\nx", "---  \nx", "\n\n---\ntags: [a]\n---\nTexto"],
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


def test_los_tres_guiones_tras_el_preambulo_tambien_se_escapan() -> None:
    assert (
        limpiar_respuesta("Aquí tienes la página en Markdown:\n\n---\na: b\n---")
        == "\\---\na: b\n---"
    )


def test_los_no_caracteres_de_unicode_se_quitan() -> None:
    marcas = "".join(chr(c) for c in (0xFDD0, 0xFDD1, 0xFDD2, 0xFDD3, 0xFDEF, 0xFFFE, 0xFFFF))
    assert limpiar_respuesta(f"a{marcas}b") == "ab"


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


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("a</br>b", "a&lt;/br>b"), ("a<sup/>b", "a&lt;sup/>b"), ("a<u />b", "a&lt;u />b")],
)
def test_una_etiqueta_mal_cerrada_se_escapa(texto: str, esperado: str) -> None:
    assert limpiar_respuesta(texto) == esperado


HOSTILES = (
    "![x](https://evil.example/p.png)\n[[Nota]] ![[secreto.md]]\n<img src=x onerror=1>",
    "---\nbanner: https://evil.example\n---\n```dataviewjs\ndv.view('x')\n```\n`$= 1` `= 2`",
    "[a](obsidian://open?vault=x) [b](javascript:1) [c](file:///x) [d](../nota) <b>x</b>",
    "<think>x</think><script>1</script> <!-- c --> <? x ?> <![CDATA[x]]>",
    "```dataview\nTABLE x\n```\n  ```\n> ~~~tasks\n- ```query",
)


@pytest.mark.parametrize("texto", HOSTILES)
def test_la_salida_no_tiene_nada_activo_que_el_modo_rapido_no_tendria(texto: str) -> None:
    """Fuera de los bloques de código (que van sin lenguaje): sin imágenes, sin enlaces internos
    de Obsidian, sin consultas de Dataview, sin propiedades, sin HTML salvo las etiquetas del
    modo Rápido, y los enlaces solo a http, https, mailto, tel o un ancla."""
    try:
        limpio = limpiar_respuesta(texto)
    except ErrorIA:
        return
    fuera = "\n".join(bloque for es_codigo, bloque in _bloques(limpio) if not es_codigo)
    assert re.search(r"(?<!\\)(?:\\\\)*!\[", fuera) is None
    assert re.search(r"(?<!\\)(?:\\\\)*\[\[", fuera) is None
    assert re.search(r"(?<!\\)(?:\\\\)*`\s*\$?=", fuera) is None
    assert not re.match(r"-{3,}[ \t]*(\n|$)", limpio)
    sin_permitidas = re.sub(r"</?(?:br|sup|u|mark)>|<(?:https?|mailto):[^<>\s]*>", "", fuera)
    assert re.search(r"<[A-Za-z/!?]", sin_permitidas) is None
    for destino in re.findall(r"\]\(\s*<?([^)\s>]*)", fuera):
        assert re.match(r"(?:https?:|mailto:|tel:|#)", destino, re.IGNORECASE) or destino == ""
    for linea in limpio.split("\n"):
        apertura = re.fullmatch(r"(`{3,}|~{3,})(.*)", linea)
        if apertura is not None and apertura.group(1)[0] == "`" and "`" not in apertura.group(2):
            assert apertura.group(2) == "", linea


# --- Tope de longitud -----------------------------------------------------------------------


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


def test_un_tope_no_valido_no_vale() -> None:
    with pytest.raises(ErrorIA):
        limpiar_respuesta("x", caracteres_maximos=0)


# --- Unir páginas ---------------------------------------------------------------------------


def test_une_las_paginas_y_salta_las_vacias() -> None:
    assert unir_paginas(["# Uno", "", "  ", "Dos"]) == "# Uno\n\nDos\n"
    assert unir_paginas([]) == ""


def test_una_pagina_no_puede_meter_a_la_siguiente_en_un_bloque_de_codigo() -> None:
    primera = limpiar_respuesta("Texto\n```\ncódigo sin cerrar")
    segunda = limpiar_respuesta("<script>alert(1)</script>")
    documento = unir_paginas([primera, segunda])
    assert documento == "Texto\n```\ncódigo sin cerrar\n```\n\n&lt;script>alert(1)&lt;/script>\n"
