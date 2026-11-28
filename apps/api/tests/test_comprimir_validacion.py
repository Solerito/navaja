"""`comprimir` tras la tarea 11: páginas de la entrada frente al resultado y firmas digitales.

Con `subprocess.run` simulado (corre en cualquier equipo), salvo las marcadas con el fixture
`ghostscript` (se saltan sin `gs`, fallan en la CI).
"""

import io
import random
import subprocess
import zlib
from collections.abc import Callable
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


def bytes_pdf(
    paginas: int, *, relleno: int = 0, firma: Callable[[pikepdf.Pdf], None] | None = None
) -> bytes:
    """`paginas` páginas en blanco; con `relleno`, un flujo sin usar de ese tamaño (para que
    pese más que lo que «comprime» el Ghostscript simulado); con `firma`, se aplica al PDF."""
    with pikepdf.new() as pdf:
        for _ in range(paginas):
            pdf.add_blank_page()
        if relleno:
            # Aleatorio: pikepdf comprime los flujos al guardar y unos ceros no pesarían nada.
            pdf.Root.Relleno = pdf.make_stream(random.Random(1).randbytes(relleno))
        if firma is not None:
            firma(pdf)
        return _guardar(pdf)


def firma_con_valor(pdf: pikepdf.Pdf) -> None:
    campo = pdf.make_indirect(
        pikepdf.Dictionary(
            FT=pikepdf.Name.Sig,
            T=pikepdf.String("Firma1"),
            V=pikepdf.Dictionary(Type=pikepdf.Name.Sig, Filter=pikepdf.Name("/Adobe.PPKLite")),
        )
    )
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]))


def solo_sigflags(pdf: pikepdf.Pdf) -> None:
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), SigFlags=3)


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

    def __init__(self) -> None:
        self.salida = bytes_pdf(1)
        self.llamadas = 0

    def __call__(self, argumentos: list[str], **_: Any) -> subprocess.CompletedProcess[None]:
        self.llamadas += 1
        [destino] = [a for a in argumentos if a.startswith("-sOutputFile=")]
        Path(destino.removeprefix("-sOutputFile=").replace("%%", "%")).write_bytes(self.salida)
        return subprocess.CompletedProcess(argumentos, 0)


@pytest.fixture
def gs(monkeypatch: pytest.MonkeyPatch) -> _Gs:
    falso = _Gs()
    monkeypatch.setattr(modulo.shutil, "which", lambda nombre: f"/usr/bin/{nombre}")
    monkeypatch.setattr(modulo.subprocess, "run", falso)
    return falso


def _entrada(tmp_path: Path, datos: bytes) -> Path:
    ruta = tmp_path / "entrada.pdf"
    ruta.write_bytes(datos)
    return ruta


# --- Páginas ---------------------------------------------------------------------------------


def test_mismas_paginas_y_pesa_menos_devuelve_el_comprimido(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    gs.salida = bytes_pdf(3)
    entrada = _entrada(tmp_path, bytes_pdf(3, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert (resultado.nombre_sugerido, resultado.aviso) == ("comprimido.pdf", None)


@pytest.mark.parametrize("paginas_salida", [1, 2, 4])
def test_si_el_comprimido_tiene_otras_paginas_devuelve_el_original(
    paginas_salida: int, gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    gs.salida = bytes_pdf(paginas_salida)
    entrada = _entrada(tmp_path, bytes_pdf(3, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.nombre_sugerido == "original.pdf"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()
    assert sorted(p.name for p in carpeta_trabajo.iterdir()) == ["original.pdf"]


@pytest.mark.parametrize(
    "salida",
    [
        b"%PDF-1.7\n" + b"x" * 500,
        bytes_pdf(0),
        b"%PDF-1.7\n%%EOF\n",
    ],
    ids=["basura", "cero-paginas", "solo-fin"],
)
def test_si_el_comprimido_no_se_puede_leer_devuelve_el_original(
    salida: bytes, gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    gs.salida = salida
    entrada = _entrada(tmp_path, bytes_pdf(1, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.ruta.read_bytes() == entrada.read_bytes()


def test_si_el_comprimido_sale_cifrado_devuelve_el_original(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    salida = io.BytesIO()
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.save(salida, encryption=pikepdf.Encryption(owner="o", user=""))
    gs.salida = salida.getvalue()
    entrada = _entrada(tmp_path, bytes_pdf(1, relleno=RELLENO))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"


# --- Firmas -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "firma", [firma_con_valor, solo_sigflags, firma_heredada], ids=lambda f: f.__name__
)
def test_si_tenia_firma_y_se_devuelve_el_comprimido_avisa(
    firma: Callable[[pikepdf.Pdf], None], gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    entrada = _entrada(tmp_path, bytes_pdf(1, relleno=RELLENO, firma=firma))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.nombre_sugerido == "comprimido.pdf"
    assert resultado.aviso == "firma-invalidada"


@pytest.mark.parametrize("firma", [campo_de_firma_vacio, campos_en_bucle], ids=lambda f: f.__name__)
def test_sin_firma_con_valor_no_avisa(
    firma: Callable[[pikepdf.Pdf], None], gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    entrada = _entrada(tmp_path, bytes_pdf(1, relleno=RELLENO, firma=firma))
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso is None


def test_si_tenia_firma_y_se_devuelve_el_original_el_aviso_es_original_devuelto(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    # El original sale intacto: la firma sigue valiendo.
    gs.salida = bytes_pdf(2)
    datos = bytes_pdf(1, relleno=RELLENO, firma=firma_con_valor)
    entrada = _entrada(tmp_path, datos)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"
    assert resultado.ruta.read_bytes() == datos


def test_si_tenia_firma_y_no_pesa_menos_el_aviso_es_original_devuelto(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    datos = bytes_pdf(1, firma=firma_con_valor)
    gs.salida = bytes_pdf(1, relleno=RELLENO)
    resultado = ejecutar_herramienta(comprimir, [_entrada(tmp_path, datos)], carpeta_trabajo, {})
    assert resultado.aviso == "original-devuelto"


def test_tiene_firma_no_se_cuelga_con_campos_en_bucle(tmp_path: Path) -> None:
    with pikepdf.open(io.BytesIO(bytes_pdf(1, firma=campos_en_bucle))) as pdf:
        assert modulo.tiene_firma(pdf) is False


def test_un_protegido_no_llega_a_ghostscript(
    gs: _Gs, tmp_path: Path, carpeta_trabajo: Path
) -> None:
    salida = io.BytesIO()
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.save(salida, encryption=pikepdf.Encryption(owner="o", user=""))
    entrada = _entrada(tmp_path, salida.getvalue())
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
