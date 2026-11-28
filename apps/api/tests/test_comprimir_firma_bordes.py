"""`comprimir` ante firmas digitales escritas de formas poco corrientes: objetos indirectos,
ciclos en `/Kids` con la firma detrás y un hijo que cambia el tipo heredado.

Con `subprocess.run` simulado: corre en cualquier equipo. Los PDF salen del fixture `pdfs`.
"""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from navaja_api.herramientas.comprimir import comprimir
from navaja_api.herramientas.comprimir import herramienta as modulo
from navaja_api.herramientas.contrato import ejecutar_herramienta

RELLENO = 20_000


def _campo_firmado(pdf: pikepdf.Pdf) -> pikepdf.Object:
    return pdf.make_indirect(
        pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("f"), V=pikepdf.Dictionary())
    )


def sigflags_indirecto(pdf: pikepdf.Pdf) -> None:
    # 3: con el bit 2 (AppendOnly), que es el que cuenta.
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), SigFlags=pdf.make_indirect(3))


def acroform_indirecto(pdf: pikepdf.Pdf) -> None:
    pdf.Root.AcroForm = pdf.make_indirect(
        pikepdf.Dictionary(Fields=pikepdf.Array([_campo_firmado(pdf)]))
    )


def fields_indirecto(pdf: pikepdf.Pdf) -> None:
    pdf.Root.AcroForm = pikepdf.Dictionary(
        Fields=pdf.make_indirect(pikepdf.Array([_campo_firmado(pdf)]))
    )


def valor_indirecto(pdf: pikepdf.Pdf) -> None:
    valor = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.Sig, Contents=pikepdf.String(b"\x00" * 8))
    )
    campo = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Sig, V=valor))
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]))


def firma_detras_de_un_ciclo(pdf: pikepdf.Pdf) -> None:
    # `uno` → `dos` → `uno` (ciclo) y, al lado del ciclo, un hijo firmado.
    uno = pdf.make_indirect(pikepdf.Dictionary(T=pikepdf.String("a")))
    dos = pdf.make_indirect(pikepdf.Dictionary(T=pikepdf.String("b"), Kids=pikepdf.Array([uno])))
    uno.Kids = pikepdf.Array([dos, _campo_firmado(pdf)])
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([uno]))


def campo_que_es_su_propio_hijo(pdf: pikepdf.Pdf) -> None:
    campo = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("c")))
    campo.Kids = pikepdf.Array([campo])
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([campo]))


def hijo_de_texto_bajo_un_padre_de_firma(pdf: pikepdf.Pdf) -> None:
    # El hijo declara su propio tipo: es un campo de texto con valor, no una firma.
    hijo = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Tx, V=pikepdf.String("x")))
    padre = pdf.make_indirect(
        pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("p"), Kids=pikepdf.Array([hijo]))
    )
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([padre]))


def formulario_que_no_es_diccionario(pdf: pikepdf.Pdf) -> None:
    pdf.Root.AcroForm = pikepdf.Array([1, 2])


def fields_que_no_es_array(pdf: pikepdf.Pdf) -> None:
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Dictionary(FT=pikepdf.Name.Sig))


class _Gs:
    """Sustituye a `subprocess.run`: escribe un PDF de una página donde escribiría Ghostscript."""

    def __init__(self, salida: bytes) -> None:
        self.salida = salida

    def __call__(self, argumentos: list[str], **_: Any) -> subprocess.CompletedProcess[None]:
        [destino] = [a for a in argumentos if a.startswith("-sOutputFile=")]
        Path(destino.removeprefix("-sOutputFile=").replace("%%", "%")).write_bytes(self.salida)
        return subprocess.CompletedProcess(argumentos, 0)


@pytest.fixture(autouse=True)
def gs(monkeypatch: pytest.MonkeyPatch, pdfs: Any) -> None:
    monkeypatch.setattr(modulo.shutil, "which", lambda nombre: f"/usr/bin/{nombre}")
    monkeypatch.setattr(modulo.subprocess, "run", _Gs(pdfs.con_pikepdf(1)))


def _comprimir(tmp_path: Path, carpeta: Path, datos: bytes) -> str | None:
    entrada = tmp_path / "entrada firmada ñ.pdf"
    entrada.write_bytes(datos)
    resultado = ejecutar_herramienta(comprimir, [entrada], carpeta, {})
    assert resultado.nombre_sugerido == "comprimido.pdf"
    return resultado.aviso


@pytest.mark.parametrize(
    "firma",
    [
        sigflags_indirecto,
        acroform_indirecto,
        fields_indirecto,
        valor_indirecto,
        firma_detras_de_un_ciclo,
    ],
    ids=lambda f: f.__name__,
)
def test_una_firma_escrita_con_objetos_indirectos_o_tras_un_ciclo_avisa(
    firma: Callable[[pikepdf.Pdf], None], tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    datos = pdfs.con_pikepdf(1, relleno=RELLENO, ajustar=firma)
    assert _comprimir(tmp_path, carpeta_trabajo, datos) == "firma-invalidada"


@pytest.mark.parametrize(
    "formulario",
    [
        campo_que_es_su_propio_hijo,
        hijo_de_texto_bajo_un_padre_de_firma,
        formulario_que_no_es_diccionario,
        fields_que_no_es_array,
    ],
    ids=lambda f: f.__name__,
)
def test_un_formulario_raro_sin_firma_con_valor_se_comprime_sin_avisar(
    formulario: Callable[[pikepdf.Pdf], None], tmp_path: Path, carpeta_trabajo: Path, pdfs: Any
) -> None:
    datos = pdfs.con_pikepdf(1, relleno=RELLENO, ajustar=formulario)
    assert _comprimir(tmp_path, carpeta_trabajo, datos) is None
