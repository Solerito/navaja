"""`comprimir` tras la tarea 11: páginas de la entrada frente al resultado y firmas digitales.

Con `subprocess.run` simulado (corre en cualquier equipo), salvo las marcadas con el fixture
`ghostscript` (se saltan sin `gs`, fallan en la CI). Los PDF salen del fixture `pdfs`: con
`relleno`, pesan más que lo que «comprime» el Ghostscript simulado; con `ajustar`, se les pone
la firma o el formulario.
"""

import io
import random
import subprocess
import zlib
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from navaja_api.herramientas.comprimir import comprimir
from navaja_api.herramientas.comprimir import herramienta as modulo
from navaja_api.herramientas.contrato import ErrorHerramienta, ejecutar_herramienta

RELLENO = 20_000


def _guardar(pdf: pikepdf.Pdf) -> bytes:
    salida = io.BytesIO()
    pdf.save(salida)
    return salida.getvalue()


def firma_con_valor(pdf: pikepdf.Pdf) -> None:
    campo = pdf.make_indirect(
        pikepdf.Dictionary(
            FT=pikepdf.Name.Sig,
            T=pikepdf.String("Firma1"),
            V=pikepdf.Dictionary(Type=pikepdf.Name.Sig, Filter=pikepdf.Name("/Adobe.PPKLite")),
        )
    )
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]))


def sigflags_append_only(pdf: pikepdf.Pdf) -> None:
    # Bit 2 (AppendOnly): el documento tiene firmas, aunque no se vean en los campos.
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), SigFlags=2)


def sigflags_append_only_real(pdf: pikepdf.Pdf) -> None:
    # Un número real (3.0) en vez de un entero: también cuenta.
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), SigFlags=Decimal("3.0"))


def perms_docmdp(pdf: pikepdf.Pdf) -> None:
    # Firma de certificación: en `/Perms` del catálogo, sin necesidad de formulario.
    pdf.Root.Perms = pikepdf.Dictionary(
        DocMDP=pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Sig))
    )


def perms_ur3(pdf: pikepdf.Pdf) -> None:
    pdf.Root.Perms = pikepdf.Dictionary(
        UR3=pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Sig))
    )


def campo_vacio_con_sigflags_1(pdf: pikepdf.Pdf) -> None:
    # Bit 1 (SignaturesExist) solo dice que hay un campo de firma: aquí está sin firmar.
    campo = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("s")))
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]), SigFlags=1)


def firma_heredada(pdf: pikepdf.Pdf) -> None:
    # El tipo (/FT /Sig) está en el padre y el valor en el hijo.
    hijo = pdf.make_indirect(pikepdf.Dictionary(V=pikepdf.Dictionary(Type=pikepdf.Name.Sig)))
    padre = pdf.make_indirect(
        pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("p"), Kids=pikepdf.Array([hijo]))
    )
    hijo.Parent = padre
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([padre]))


def campo_de_firma_vacio(pdf: pikepdf.Pdf) -> None:
    # Un hueco para firmar, sin firmar todavía: no hay firma que se invalide.
    campo = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("s")))
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]), SigFlags=0)


def campos_en_bucle(pdf: pikepdf.Pdf) -> None:
    uno = pdf.make_indirect(pikepdf.Dictionary(T=pikepdf.String("a")))
    dos = pdf.make_indirect(pikepdf.Dictionary(T=pikepdf.String("b"), Kids=pikepdf.Array([uno])))
    uno.Kids = pikepdf.Array([dos])
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([uno]))


class _Gs:
    """Sustituye a `subprocess.run`: escribe `salida` donde Ghostscript escribiría."""

    def __init__(self, salida: bytes) -> None:
        self.salida = salida
        self.llamadas = 0

    def __call__(self, argumentos: list[str], **_: Any) -> subprocess.CompletedProcess[None]:
        self.llamadas += 1
        [destino] = [a for a in argumentos if a.startswith("-sOutputFile=")]
        Path(destino.removeprefix("-sOutputFile=").replace("%%", "%")).write_bytes(self.salida)
        return subprocess.CompletedProcess(argumentos, 0)


@pytest.fixture
def gs(monkeypatch: pytest.MonkeyPatch, pdfs: Any) -> _Gs:
    falso = _Gs(pdfs.con_pikepdf(1))
    monkeypatch.setattr(modulo.shutil, "which", lambda nombre: f"/usr/bin/{nombre}")
    monkeypatch.setattr(modulo.subprocess, "run", falso)
    return falso


def _entrada(tmp_path: Path, datos: bytes) -> Path:
    ruta = tmp_path / "entrada.pdf"
    ruta.write_bytes(datos)
    return ruta


# --- Páginas ---------------------------------------------------------------------------------


def test_mismas_paginas_y_pesa_menos_devuelve_el_comprimido(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    gs.salida = pdfs.con_pikepdf(3)
    entrada = _entrada(tmp_path, pdfs.con_pikepdf(3, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert (resultado.nombre_sugerido, resultado.aviso) == ("comprimido.pdf", None)


@pytest.mark.parametrize("paginas_salida", [1, 2, 4])
def test_si_el_comprimido_tiene_otras_paginas_devuelve_el_original(
    paginas_salida: int, gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    gs.salida = pdfs.con_pikepdf(paginas_salida)
    entrada = _entrada(tmp_path, pdfs.con_pikepdf(3, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.nombre_sugerido == "original.pdf"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()
    assert sorted(p.name for p in carpeta_trabajo.iterdir()) == ["original.pdf"]


@pytest.mark.parametrize(
    "salida",
    [
        lambda _: b"%PDF-1.7\n" + b"x" * 500,
        lambda p: p.con_pikepdf(0),
        lambda _: b"%PDF-1.7\n%%EOF\n",
    ],
    ids=["basura", "cero-paginas", "solo-fin"],
)
def test_si_el_comprimido_no_se_puede_leer_devuelve_el_original(
    salida: Callable[[Any], bytes], gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    gs.salida = salida(pdfs)
    entrada = _entrada(tmp_path, pdfs.con_pikepdf(1, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()


def test_si_el_comprimido_sale_cifrado_devuelve_el_original(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    gs.salida = pdfs.con_pikepdf(1, encryption=pikepdf.Encryption(owner="o", user=""))
    entrada = _entrada(tmp_path, pdfs.con_pikepdf(1, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"


# --- Firmas -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "firma",
    [
        firma_con_valor,
        sigflags_append_only,
        sigflags_append_only_real,
        perms_docmdp,
        perms_ur3,
        firma_heredada,
    ],
    ids=lambda f: f.__name__,
)
def test_si_tenia_firma_y_se_devuelve_el_comprimido_avisa(
    firma: Callable[[pikepdf.Pdf], None], gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    entrada = _entrada(tmp_path, pdfs.con_pikepdf(1, relleno=RELLENO, ajustar=firma))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.nombre_sugerido == "comprimido.pdf"
    assert resultado.aviso == "firma-invalidada"


@pytest.mark.parametrize(
    "firma",
    [campo_de_firma_vacio, campo_vacio_con_sigflags_1, campos_en_bucle],
    ids=lambda f: f.__name__,
)
def test_sin_firma_con_valor_no_avisa(
    firma: Callable[[pikepdf.Pdf], None], gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    entrada = _entrada(tmp_path, pdfs.con_pikepdf(1, relleno=RELLENO, ajustar=firma))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso is None


def test_si_tenia_firma_y_se_devuelve_el_original_el_aviso_es_original_devuelto(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    # El original sale intacto: la firma sigue valiendo.
    gs.salida = pdfs.con_pikepdf(2)
    datos = pdfs.con_pikepdf(1, relleno=RELLENO, ajustar=firma_con_valor)
    entrada = _entrada(tmp_path, datos)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.ruta.read_bytes() == datos


def test_si_tenia_firma_y_no_pesa_menos_el_aviso_es_original_devuelto(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    datos = pdfs.con_pikepdf(1, ajustar=firma_con_valor)
    gs.salida = pdfs.con_pikepdf(1, relleno=RELLENO)
    resultado = ejecutar_herramienta(comprimir, [_entrada(tmp_path, datos)], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"


def test_tiene_firma_no_se_cuelga_con_campos_en_bucle(pdfs: Any) -> None:
    with pikepdf.open(io.BytesIO(pdfs.con_pikepdf(1, ajustar=campos_en_bucle))) as pdf:
        assert modulo.tiene_firma(pdf) is False


def _con_campos(pdf: pikepdf.Pdf, *, firmado_primero: bool, campos_de_texto: int) -> None:
    texto = [pikepdf.Dictionary(FT=pikepdf.Name.Tx, V=pikepdf.String("x"))] * campos_de_texto
    firmado = [pikepdf.Dictionary(FT=pikepdf.Name.Sig, V=pikepdf.Dictionary())]
    campos = firmado + texto if firmado_primero else texto
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(campos))


def test_una_firma_delante_de_mas_campos_que_el_tope_avisa() -> None:
    # Se recorren desde el final: antes, el tope se alcanzaba con los de texto y la firma del
    # principio no se veía.
    with pikepdf.new() as pdf:
        _con_campos(pdf, firmado_primero=True, campos_de_texto=modulo.MAXIMO_CAMPOS + 50)
        assert modulo.tiene_firma(pdf) is True


@pytest.mark.parametrize(("campos", "firmado"), [(10, False), (11, True)])
def test_al_pasar_del_tope_de_campos_se_da_por_firmado(
    campos: int, firmado: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Mejor un aviso de más que perder una firma sin decirlo.
    monkeypatch.setattr(modulo, "MAXIMO_CAMPOS", 10)
    with pikepdf.new() as pdf:
        _con_campos(pdf, firmado_primero=False, campos_de_texto=campos)
        assert modulo.tiene_firma(pdf) is firmado


def test_el_tope_cuenta_tambien_los_hijos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo, "MAXIMO_CAMPOS", 10)
    with pikepdf.new() as pdf:
        hijos = [pikepdf.Dictionary(V=pikepdf.String("x"))] * 10
        padre = pikepdf.Dictionary(FT=pikepdf.Name.Tx, Kids=pikepdf.Array(hijos))
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([padre]))
        assert modulo.tiene_firma(pdf) is True


def test_un_protegido_no_llega_a_ghostscript(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    datos = pdfs.con_pikepdf(1, encryption=pikepdf.Encryption(owner="o", user=""))
    entrada = _entrada(tmp_path, datos)
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert error.value.codigo == "pdf-protegido"
    assert gs.llamadas == 0


# --- Con Ghostscript de verdad --------------------------------------------------------------


def _con_imagen_y_firma(paginas: int) -> bytes:
    """Páginas con una imagen de ruido que Ghostscript reduce, y una firma (sin criptografía:
    basta con el campo para que `comprimir` la vea)."""
    lado = 600
    pixeles = zlib.compress(random.Random(5).randbytes(lado * lado * 3), 1)
    with pikepdf.new() as pdf:
        imagen = pdf.make_stream(
            pixeles,
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=lado,
            Height=lado,
            ColorSpace=pikepdf.Name.DeviceRGB,
            BitsPerComponent=8,
            Filter=pikepdf.Name.FlateDecode,
        )
        for _ in range(paginas):
            pagina = pdf.add_blank_page(page_size=(200, 200))
            pagina.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=imagen))
            pagina.Contents = pdf.make_stream(b"q 100 0 0 100 50 50 cm /Im0 Do Q")
        firma_con_valor(pdf)
        return _guardar(pdf)


@pytest.mark.usefixtures("ghostscript")
def test_con_gs_mismas_paginas_y_avisa_de_la_firma(tmp_path: Path, carpeta_trabajo: Path) -> None:
    entrada = _entrada(tmp_path, _con_imagen_y_firma(3))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {"nivel": "alta"})
    assert resultado.nombre_sugerido == "comprimido.pdf"
    assert resultado.aviso == "firma-invalidada"
    with pikepdf.open(resultado.ruta) as pdf:
        assert len(pdf.pages) == 3
