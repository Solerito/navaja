"""`ejecutar_herramienta` valida las opciones que llegan como `dict` desde la API."""

import logging
import traceback
from collections.abc import Callable
from pathlib import Path

import pytest

from navaja_api.herramientas.contrato import ErrorHerramienta, ejecutar_herramienta
from navaja_api.herramientas.ejemplo_servidor import Opciones, ejemplo_servidor

CrearPdf = Callable[..., Path]

SECRETO = "valor-muy-concreto-ñ"


def test_un_dict_vacio_vale_para_la_herramienta_de_ejemplo(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    resultado = ejecutar_herramienta(ejemplo_servidor, [pdf_de_prueba()], carpeta_trabajo, {})
    assert resultado.ruta.is_file()


def test_las_opciones_ya_construidas_siguen_valiendo(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    resultado = ejecutar_herramienta(
        ejemplo_servidor, [pdf_de_prueba()], carpeta_trabajo, Opciones()
    )
    assert resultado.ruta.is_file()


@pytest.mark.parametrize(
    "opciones",
    [{"clave": SECRETO}, [SECRETO], SECRETO, 3, None],
    ids=["clave-que-sobra", "lista", "texto", "numero", "nada"],
)
def test_unas_opciones_no_validas_fallan_sin_rastro_del_valor(
    opciones: object,
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG), pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(
            ejemplo_servidor,
            [pdf_de_prueba()],
            carpeta_trabajo,
            opciones,  # type: ignore[arg-type]
        )
    assert error.value.codigo == "opciones-no-validas"
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    assert SECRETO not in "".join(traceback.format_exception(error.value))
    assert SECRETO not in caplog.text
    # No se ha ejecutado: no hay salida en la carpeta.
    assert list(carpeta_trabajo.iterdir()) == []


def test_la_entrada_se_valida_antes_que_las_opciones(tmp_path: Path, carpeta_trabajo: Path) -> None:
    falso = tmp_path / "falso.pdf"
    falso.write_bytes(b"MZ")
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(ejemplo_servidor, [falso], carpeta_trabajo, {"clave": 1})
    assert error.value.codigo == "no-es-pdf"
