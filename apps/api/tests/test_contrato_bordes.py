"""Casos límite del contrato de servidor: entradas raras y herramientas que se portan mal."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from navaja_api.herramientas.contrato import (
    Entrada,
    ErrorHerramienta,
    Ficha,
    Herramienta,
    Limites,
    Resultado,
    ejecutar_herramienta,
)
from navaja_api.herramientas.registro import HERRAMIENTAS
from navaja_api.seguridad.validacion import validar_entrada

CrearPdf = Callable[..., Path]

LIMITE = 1024
NOMBRE = "nombre-muy-concreto-ñ"

herramientas = pytest.mark.parametrize(
    "herramienta", list(HERRAMIENTAS.values()), ids=list(HERRAMIENTAS.keys())
)


class _Opciones(BaseModel):
    pass


_FICHA = Ficha(
    id="falsa",
    donde="servidor",
    entrada=Entrada(minimo_archivos=1, maximo_archivos=2),
    limites=Limites(tamano_maximo_bytes=LIMITE, paginas_maximas=2),
)


class _Falsa:
    """Herramienta falsa: `accion` decide qué devuelve o lanza; cuenta sus ejecuciones."""

    ficha = _FICHA
    tipo_opciones = _Opciones

    def __init__(self, accion: Callable[[list[Path], Path], Resultado] | None = None) -> None:
        self.accion = accion or _copiar
        self.ejecuciones = 0

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: _Opciones
    ) -> Resultado:
        self.ejecuciones += 1
        return self.accion(archivos, carpeta_trabajo)


def _copiar(archivos: list[Path], carpeta: Path) -> Resultado:
    destino = carpeta / "salida.pdf"
    destino.write_bytes(archivos[0].read_bytes())
    return Resultado(destino, "application/pdf", "salida.pdf")


def _ejecutar(herramienta: Any, archivos: list[Path], carpeta: Path) -> ErrorHerramienta:
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, archivos, carpeta, _Opciones())
    return error.value


def _escribir(carpeta: Path, nombre: str, datos: bytes) -> Path:
    ruta = carpeta / nombre
    ruta.write_bytes(datos)
    return ruta


# --- Entradas raras -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "datos",
    [b"", b"%PDF", b" %PDF-1.4\n%%EOF\n", b"\xef\xbb\xbf%PDF-1.4\n%%EOF\n", b"%pdf-1.4\n"],
    ids=["vacio", "4-bytes", "espacio-delante", "bom-delante", "minusculas"],
)
def test_cabecera_incorrecta_no_es_pdf(datos: bytes, tmp_path: Path, carpeta_trabajo: Path) -> None:
    herramienta = _Falsa()
    archivo = _escribir(tmp_path, "archivo.pdf", datos)
    assert _ejecutar(herramienta, [archivo], carpeta_trabajo).codigo == "no-es-pdf"
    assert herramienta.ejecuciones == 0


def test_solo_la_cabecera_no_es_un_pdf_que_se_pueda_leer(tmp_path: Path) -> None:
    # Desde la tarea 11 se abre con pikepdf: la cabecera sola no basta.
    with pytest.raises(ErrorHerramienta) as error:
        validar_entrada(_FICHA, [_escribir(tmp_path, "minimo.pdf", b"%PDF-")])
    assert error.value.codigo == "pdf-danado"


def test_justo_en_el_limite_se_procesa(pdf_de_prueba: CrearPdf, carpeta_trabajo: Path) -> None:
    herramienta = _Falsa()
    pdf = pdf_de_prueba(tamano=LIMITE)
    assert pdf.stat().st_size == LIMITE
    resultado = ejecutar_herramienta(herramienta, [pdf], carpeta_trabajo, _Opciones())
    assert resultado.ruta.read_bytes() == pdf.read_bytes()


def test_el_segundo_archivo_tambien_cuenta_para_el_limite(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    herramienta = _Falsa()
    archivos = [pdf_de_prueba("a.pdf"), pdf_de_prueba("b.pdf", tamano=LIMITE + 1)]
    assert _ejecutar(herramienta, archivos, carpeta_trabajo).codigo == "demasiado-grande"
    assert herramienta.ejecuciones == 0


def test_una_ruta_que_no_existe_falla_sin_filtrar_la_ruta(
    tmp_path: Path, carpeta_trabajo: Path
) -> None:
    ruta = tmp_path / f"{NOMBRE}.pdf"
    error = _ejecutar(_Falsa(), [ruta], carpeta_trabajo)
    assert error.codigo == "desconocido"
    assert NOMBRE not in str(error)
    assert error.__cause__ is None


def test_una_carpeta_en_vez_de_un_archivo_falla_sin_filtrar_la_ruta(
    tmp_path: Path, carpeta_trabajo: Path
) -> None:
    carpeta = tmp_path / f"{NOMBRE}.pdf"
    carpeta.mkdir()
    herramienta = _Falsa()
    error = _ejecutar(herramienta, [carpeta], carpeta_trabajo)
    assert error.codigo == "desconocido"
    assert NOMBRE not in str(error)
    assert herramienta.ejecuciones == 0


def test_dos_veces_el_mismo_archivo_cuenta_como_dos(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    pdf = pdf_de_prueba()
    ejecutar_herramienta(_Falsa(), [pdf, pdf], carpeta_trabajo, _Opciones())
    assert _ejecutar(_Falsa(), [pdf, pdf, pdf], carpeta_trabajo).codigo == "demasiados-archivos"


@pytest.mark.parametrize(
    "nombre", ["mi informe.v2.final.pdf", "Año fiscal – cuentas ñ é.pdf", "informe"]
)
def test_nombres_con_tildes_espacios_y_puntos(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, nombre: str
) -> None:
    resultado = ejecutar_herramienta(
        _Falsa(), [pdf_de_prueba(nombre)], carpeta_trabajo, _Opciones()
    )
    assert resultado.ruta.is_file()


# --- Herramientas que devuelven algo fuera de la carpeta del trabajo --------------------------


def test_rechaza_una_ruta_con_puntos_que_sale_de_la_carpeta(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def escapar(archivos: list[Path], carpeta: Path) -> Resultado:
        destino = carpeta / ".." / "escapado.pdf"
        destino.write_bytes(b"%PDF-1.4\n%%EOF\n")
        return Resultado(destino, "application/pdf", "copia.pdf")

    assert _ejecutar(_Falsa(escapar), [pdf_de_prueba()], carpeta_trabajo).codigo == "desconocido"


def test_rechaza_un_enlace_simbolico_que_apunta_fuera(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, tmp_path: Path
) -> None:
    fuera = _escribir(tmp_path, "fuera.pdf", b"%PDF-1.4\n%%EOF\n")
    enlace = carpeta_trabajo / "enlace.pdf"
    try:
        os.symlink(fuera, enlace)
    except OSError as error:  # Windows sin modo desarrollador ni permisos de administrador.
        pytest.skip(f"No se pueden crear enlaces simbólicos aquí: {error.__class__.__name__}")

    def devolver_enlace(archivos: list[Path], carpeta: Path) -> Resultado:
        return Resultado(enlace, "application/pdf", "copia.pdf")

    error = _ejecutar(_Falsa(devolver_enlace), [pdf_de_prueba()], carpeta_trabajo)
    assert error.codigo == "desconocido"


def test_rechaza_una_carpeta_como_resultado(pdf_de_prueba: CrearPdf, carpeta_trabajo: Path) -> None:
    def devolver_carpeta(archivos: list[Path], carpeta: Path) -> Resultado:
        return Resultado(carpeta, "application/pdf", "copia.pdf")

    error = _ejecutar(_Falsa(devolver_carpeta), [pdf_de_prueba()], carpeta_trabajo)
    assert error.codigo == "desconocido"


def test_rechaza_algo_que_no_es_un_resultado(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def devolver_ruta(archivos: list[Path], carpeta: Path) -> Resultado:
        return _copiar(archivos, carpeta).ruta  # type: ignore[return-value]

    error = _ejecutar(_Falsa(devolver_ruta), [pdf_de_prueba()], carpeta_trabajo)
    assert error.codigo == "desconocido"


# --- Ningún ErrorHerramienta lleva la ruta ni el nombre del archivo ---------------------------


@pytest.mark.parametrize(
    "excepcion",
    [OSError, ValueError, KeyError, MemoryError],
    ids=lambda clase: clase.__name__,
)
def test_las_excepciones_inesperadas_no_filtran_la_ruta(
    excepcion: type[Exception], pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def fallar(archivos: list[Path], carpeta: Path) -> Resultado:
        raise excepcion(str(archivos[0]))

    pdf = pdf_de_prueba(f"{NOMBRE}.pdf")
    error = _ejecutar(_Falsa(fallar), [pdf], carpeta_trabajo)
    assert error.codigo == "desconocido"
    assert NOMBRE not in str(error)
    assert error.__cause__ is None


def test_un_error_herramienta_propio_no_filtra_el_nombre_en_el_mensaje(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    # ErrorHerramienta ya no admite un mensaje propio: intentarlo es un TypeError, que acaba
    # como «desconocido» sin el nombre.
    def fallar(archivos: list[Path], carpeta: Path) -> Resultado:
        raise ErrorHerramienta("no-es-pdf", f"{archivos[0].name} está dañado")  # type: ignore[call-arg]

    error = _ejecutar(_Falsa(fallar), [pdf_de_prueba(f"{NOMBRE}.pdf")], carpeta_trabajo)
    assert error.codigo == "desconocido"
    assert NOMBRE not in str(error)
    assert NOMBRE not in error.mensaje
    with pytest.raises(TypeError):
        ErrorHerramienta("no-es-pdf", "mensaje propio")  # type: ignore[call-arg]


def test_un_error_herramienta_propio_no_arrastra_la_ruta_en_la_causa(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def fallar(archivos: list[Path], carpeta: Path) -> Resultado:
        try:
            archivos[0].with_suffix(".no-existe").read_bytes()
        except OSError as causa:
            raise ErrorHerramienta("no-es-pdf") from causa
        raise AssertionError("no debería llegar aquí")

    error = _ejecutar(_Falsa(fallar), [pdf_de_prueba(f"{NOMBRE}.pdf")], carpeta_trabajo)
    cadena: list[str] = []
    actual: BaseException | None = error
    while actual is not None:
        cadena.append(str(actual))
        actual = actual.__cause__ or actual.__context__
    assert all(NOMBRE not in texto for texto in cadena)


# --- Contrato común, bordes, para cada herramienta registrada ----------------------------------


def _relleno(crear: CrearPdf, cantidad: int) -> list[Path]:
    return [crear(f"relleno-{i}.pdf") for i in range(max(cantidad, 0))]


@herramientas
def test_archivo_vacio_no_es_pdf(
    herramienta: Herramienta[Any], pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, tmp_path: Path
) -> None:
    vacio = _escribir(tmp_path, "vacio.pdf", b"")
    archivos = [vacio, *_relleno(pdf_de_prueba, herramienta.ficha.entrada.minimo_archivos - 1)]
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones())
    assert error.value.codigo == "no-es-pdf"


@herramientas
def test_justo_en_el_limite_pasa_la_validacion(
    herramienta: Herramienta[Any], pdf_de_prueba: CrearPdf
) -> None:
    limite = herramienta.ficha.limites.tamano_maximo_bytes
    pdf = pdf_de_prueba("limite.pdf", tamano=limite)
    assert pdf.stat().st_size == limite
    archivos = [pdf, *_relleno(pdf_de_prueba, herramienta.ficha.entrada.minimo_archivos - 1)]
    validar_entrada(herramienta.ficha, archivos)


@herramientas
def test_con_nombres_raros_devuelve_un_resultado(
    herramienta: Herramienta[Any],
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    requerir_programas: Callable[[object], None],
) -> None:
    requerir_programas(herramienta)
    archivos = [
        pdf_de_prueba("mi informe ñ.v2.final.pdf"),
        *_relleno(pdf_de_prueba, herramienta.ficha.entrada.minimo_archivos - 1),
    ]
    resultado = ejecutar_herramienta(
        herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones()
    )
    assert resultado.ruta.is_file()
    assert resultado.ruta.resolve().is_relative_to(carpeta_trabajo.resolve())
