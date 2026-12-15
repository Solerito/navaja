"""Ejecutar una herramienta no deja el nombre del archivo en los registros."""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from navaja_api.herramientas.contrato import Herramienta, ejecutar_herramienta
from navaja_api.herramientas.registro import HERRAMIENTAS

CrearPdf = Callable[..., Path]

NOMBRE = "nombre-muy-concreto-ñ"


@pytest.mark.parametrize("herramienta", list(HERRAMIENTAS.values()), ids=list(HERRAMIENTAS.keys()))
def test_los_registros_no_contienen_el_nombre_del_archivo(
    herramienta: Herramienta[Any],
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    caplog: pytest.LogCaptureFixture,
    requerir_programas: Callable[[object], None],
) -> None:
    requerir_programas(herramienta)
    archivos = [
        pdf_de_prueba(f"{NOMBRE}.pdf" if i == 0 else f"{NOMBRE}-{i}.pdf")
        for i in range(herramienta.ficha.entrada.minimo_archivos)
    ]
    with caplog.at_level(logging.DEBUG):
        resultado = ejecutar_herramienta(
            herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones()
        )

    assert NOMBRE not in caplog.text
    assert all(NOMBRE not in registro.getMessage() for registro in caplog.records)
    assert NOMBRE not in resultado.nombre_sugerido
    assert NOMBRE not in resultado.ruta.name
