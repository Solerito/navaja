"""Batería común que toda herramienta registrada debe pasar."""

import pickle
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, ValidationError

from navaja_api.config import CADUCIDAD_S_POR_DEFECTO
from navaja_api.herramientas.contrato import (
    MENSAJES,
    TIPOS_MIME_PERMITIDOS,
    CodigoError,
    Entrada,
    ErrorHerramienta,
    Ficha,
    Herramienta,
    Limites,
    Resultado,
    ejecutar_herramienta,
)
from navaja_api.herramientas.registro import HERRAMIENTAS
from navaja_api.trabajos.gestor import MARGEN_DESCARGA_S

CrearPdf = Callable[..., Path]

herramientas = pytest.mark.parametrize(
    "herramienta", list(HERRAMIENTAS.values()), ids=list(HERRAMIENTAS.keys())
)


def _pdfs(crear: CrearPdf, cantidad: int) -> list[Path]:
    return [crear(f"relleno-{i}.pdf") for i in range(max(cantidad, 0))]


def _sin_rastro(error: ErrorHerramienta, texto: str) -> None:
    """El error no lleva `texto` ni en su mensaje ni en su traza, ni arrastra otra excepción."""
    assert error.__cause__ is None
    assert error.__context__ is None
    assert texto not in str(error)
    assert texto not in error.mensaje
    assert texto not in "".join(traceback.format_exception(error))


def _contenido(carpeta: Path) -> dict[Path, bytes]:
    return {ruta: ruta.read_bytes() for ruta in carpeta.rglob("*") if ruta.is_file()}


@herramientas
def test_la_ficha_coincide_con_su_clave(herramienta: Herramienta[Any]) -> None:
    assert HERRAMIENTAS[herramienta.ficha.id] is herramienta


@herramientas
def test_las_opciones_se_construyen_sin_argumentos(herramienta: Herramienta[Any]) -> None:
    assert isinstance(herramienta.tipo_opciones(), BaseModel)


@herramientas
def test_sin_archivos(herramienta: Herramienta[Any], carpeta_trabajo: Path) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, [], carpeta_trabajo, herramienta.tipo_opciones())
    assert error.value.codigo == "sin-archivos"


@herramientas
def test_demasiados_archivos(
    herramienta: Herramienta[Any], pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    archivos = _pdfs(pdf_de_prueba, herramienta.ficha.entrada.maximo_archivos + 1)
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones())
    assert error.value.codigo == "demasiados-archivos"


@herramientas
def test_ejecutable_renombrado_no_es_pdf(
    herramienta: Herramienta[Any], pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, tmp_path: Path
) -> None:
    falso = tmp_path / "virus.pdf"
    falso.write_bytes(b"MZ\x90\x00\x03\x00" + b"\x00" * 64)
    archivos = [falso, *_pdfs(pdf_de_prueba, herramienta.ficha.entrada.minimo_archivos - 1)]
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones())
    assert error.value.codigo == "no-es-pdf"


@herramientas
def test_un_byte_por_encima_del_limite(
    herramienta: Herramienta[Any], pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    limite = herramienta.ficha.limites.tamano_maximo_bytes
    grande = pdf_de_prueba("grande.pdf", tamano=limite + 1)
    assert grande.stat().st_size == limite + 1
    archivos = [grande, *_pdfs(pdf_de_prueba, herramienta.ficha.entrada.minimo_archivos - 1)]
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones())
    assert error.value.codigo == "demasiado-grande"


@herramientas
def test_con_pdf_valido_escribe_solo_en_la_carpeta_del_trabajo(
    herramienta: Herramienta[Any],
    pdf_de_prueba: CrearPdf,
    carpeta_trabajo: Path,
    tmp_path: Path,
    requerir_programas: Callable[[object], None],
) -> None:
    requerir_programas(herramienta)
    archivos = _pdfs(pdf_de_prueba, herramienta.ficha.entrada.minimo_archivos)
    antes = {r: d for r, d in _contenido(tmp_path).items() if not r.is_relative_to(carpeta_trabajo)}

    resultado = ejecutar_herramienta(
        herramienta, archivos, carpeta_trabajo, herramienta.tipo_opciones()
    )

    assert isinstance(resultado, Resultado)
    assert resultado.ruta.is_file()
    assert resultado.ruta.is_absolute()
    assert resultado.ruta == resultado.ruta.resolve()
    assert resultado.ruta.is_relative_to(carpeta_trabajo.resolve())
    assert resultado.tipo_mime in TIPOS_MIME_PERMITIDOS
    assert resultado.ruta.stat().st_size > 0
    assert resultado.tipo_mime
    assert resultado.nombre_sugerido
    despues = {
        r: d for r, d in _contenido(tmp_path).items() if not r.is_relative_to(carpeta_trabajo)
    }
    assert despues == antes


class _Opciones(BaseModel):
    pass


_FICHA_FALSA = Ficha(
    id="falsa",
    donde="servidor",
    entrada=Entrada(minimo_archivos=1, maximo_archivos=1),
    limites=Limites(tamano_maximo_bytes=1024, paginas_maximas=1),
)


class _FueraDeLaCarpeta:
    ficha = _FICHA_FALSA
    tipo_opciones = _Opciones

    def __init__(self, destino: Path) -> None:
        self.destino = destino

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: _Opciones
    ) -> Resultado:
        self.destino.write_bytes(b"%PDF-1.4\n%%EOF\n")
        return Resultado(self.destino, "application/pdf", "copia.pdf")


class _QueFalla:
    ficha = _FICHA_FALSA
    tipo_opciones = _Opciones

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: _Opciones
    ) -> Resultado:
        raise RuntimeError("secreto.pdf")


def test_rechaza_un_resultado_fuera_de_la_carpeta(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, tmp_path: Path
) -> None:
    herramienta = _FueraDeLaCarpeta(tmp_path / "fuera.pdf")
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, [pdf_de_prueba()], carpeta_trabajo, _Opciones())
    assert error.value.codigo == "desconocido"


def test_rechaza_un_resultado_que_no_existe(pdf_de_prueba: CrearPdf, carpeta_trabajo: Path) -> None:
    class _SinSalida(_QueFalla):
        def ejecutar(self, archivos, carpeta_trabajo, opciones):  # type: ignore[override]
            return Resultado(carpeta_trabajo / "no-existe.pdf", "application/pdf", "copia.pdf")

    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(_SinSalida(), [pdf_de_prueba()], carpeta_trabajo, _Opciones())
    assert error.value.codigo == "desconocido"


def test_los_errores_inesperados_no_filtran_nombres(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(_QueFalla(), [pdf_de_prueba()], carpeta_trabajo, _Opciones())
    assert error.value.codigo == "desconocido"
    assert "secreto.pdf" not in str(error.value)
    assert "secreto.pdf" not in error.value.mensaje
    _sin_rastro(error.value, "secreto.pdf")


def test_cada_codigo_tiene_mensaje() -> None:
    assert set(MENSAJES) == set(get_args(CodigoError))
    for codigo in get_args(CodigoError):
        assert ErrorHerramienta(codigo).mensaje == MENSAJES[codigo]


@pytest.mark.parametrize(
    "datos",
    [
        {"id": "Con Mayusculas", "donde": "servidor"},
        {"id": "doble--guion", "donde": "servidor"},
        {"id": "-inicio", "donde": "servidor"},
        {"id": "valida", "donde": "navegador"},
    ],
)
def test_ficha_invalida(datos: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Ficha(
            **datos,
            entrada=Entrada(minimo_archivos=1, maximo_archivos=1),
            limites=Limites(tamano_maximo_bytes=1, paginas_maximas=1),
        )


def test_entrada_y_limites_invalidos() -> None:
    with pytest.raises(ValidationError):
        Entrada(minimo_archivos=2, maximo_archivos=1)
    with pytest.raises(ValidationError):
        Entrada(minimo_archivos=0, maximo_archivos=1)
    with pytest.raises(ValidationError):
        Limites(tamano_maximo_bytes=0, paginas_maximas=1)
    with pytest.raises(ValidationError):
        Limites(tamano_maximo_bytes=1, paginas_maximas=-1)
    for tiempo in (0, -1):
        with pytest.raises(ValidationError):
            Limites(tamano_maximo_bytes=1, paginas_maximas=1, tiempo_maximo_s=tiempo)


def test_el_tiempo_maximo_de_la_ficha_es_opcional() -> None:
    """Sin él, el trabajo usa el del servidor (`NAVAJA_TIEMPO_MAXIMO_S`)."""
    assert Limites(tamano_maximo_bytes=1, paginas_maximas=1).tiempo_maximo_s is None
    limites = Limites(tamano_maximo_bytes=1, paginas_maximas=1, tiempo_maximo_s=240)
    assert limites.tiempo_maximo_s == 240


@herramientas
def test_el_tiempo_de_cada_herramienta_cabe_en_la_caducidad(herramienta: Herramienta[Any]) -> None:
    """Un trabajo de la herramienta, con la cola vacía, termina y deja tiempo para descargarlo
    antes de caducar: si no, `GestorTrabajos.reservar` lo rechazaría siempre con `cola-llena`.
    La espera detrás de otros trabajos (y lo que tarda la subida) la miran `reservar` y `encolar`
    con cada trabajo."""
    tiempo = herramienta.ficha.limites.tiempo_maximo_s
    if tiempo is not None:
        assert tiempo + MARGEN_DESCARGA_S <= CADUCIDAD_S_POR_DEFECTO


@pytest.mark.parametrize("tamano", [400, 1000, 1001, 99_999, 100_000, 100_001])
def test_el_pdf_de_prueba_tiene_el_tamano_pedido(pdf_de_prueba: CrearPdf, tamano: int) -> None:
    datos = pdf_de_prueba(tamano=tamano).read_bytes()
    assert len(datos) == tamano
    assert datos.startswith(b"%PDF-1.4\n")


NOMBRE = "nombre-muy-concreto-ñ"


class _Configurable:
    """Herramienta falsa cuyo `ejecutar` delega en una función."""

    ficha = _FICHA_FALSA
    tipo_opciones = _Opciones

    def __init__(self, accion: Any) -> None:
        self.accion = accion

    def ejecutar(
        self, archivos: list[Path], carpeta_trabajo: Path, opciones: _Opciones
    ) -> Resultado:
        return self.accion(archivos, carpeta_trabajo)


def _error_de(herramienta: Any, archivos: list[Path], carpeta: Path) -> ErrorHerramienta:
    with pytest.raises(ErrorHerramienta) as error:
        ejecutar_herramienta(herramienta, archivos, carpeta, _Opciones())
    return error.value


def test_un_error_herramienta_encadenado_no_arrastra_la_ruta(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def fallar(archivos: list[Path], carpeta: Path) -> Resultado:
        raise ErrorHerramienta("no-es-pdf") from OSError(f"No se pudo abrir {archivos[0]}")

    error = _error_de(_Configurable(fallar), [pdf_de_prueba(f"{NOMBRE}.pdf")], carpeta_trabajo)
    assert error.codigo == "no-es-pdf"
    _sin_rastro(error, NOMBRE)


def test_una_excepcion_inesperada_no_arrastra_la_ruta(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def fallar(archivos: list[Path], carpeta: Path) -> Resultado:
        try:
            raise OSError(f"No se pudo abrir {archivos[0]}")
        except OSError as causa:
            raise ValueError(str(archivos[0])) from causa

    error = _error_de(_Configurable(fallar), [pdf_de_prueba(f"{NOMBRE}.pdf")], carpeta_trabajo)
    assert error.codigo == "desconocido"
    _sin_rastro(error, NOMBRE)


@pytest.mark.parametrize("codigo", get_args(CodigoError))
def test_error_herramienta_sobrevive_a_pickle(codigo: CodigoError) -> None:
    copia = pickle.loads(pickle.dumps(ErrorHerramienta(codigo)))
    assert isinstance(copia, ErrorHerramienta)
    assert copia.codigo == codigo
    assert copia.mensaje == MENSAJES[codigo]
    assert str(copia) == MENSAJES[codigo]


def _escribir_salida(carpeta: Path) -> Path:
    destino = carpeta / "salida.pdf"
    destino.write_bytes(b"%PDF-1.4\n%%EOF\n")
    return destino


@pytest.mark.parametrize("tipo_mime", ["text/html", "application/octet-stream", "", "PDF"])
def test_rechaza_un_tipo_mime_no_permitido(
    tipo_mime: str, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def devolver(archivos: list[Path], carpeta: Path) -> Resultado:
        return Resultado(_escribir_salida(carpeta), tipo_mime, "copia.pdf")

    error = _error_de(_Configurable(devolver), [pdf_de_prueba()], carpeta_trabajo)
    assert error.codigo == "desconocido"


@pytest.mark.parametrize(
    "nombre",
    [
        "../copia.pdf",
        "..\\copia.pdf",
        "",
        "copia.pdf\n",
        "copia\n.pdf",
        "copia",
        "Copia.pdf",
        "mi copia.pdf",
        f"{NOMBRE}.pdf",
        ".pdf",
        "copia.",
    ],
)
def test_rechaza_un_nombre_sugerido_no_valido(
    nombre: str, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def devolver(archivos: list[Path], carpeta: Path) -> Resultado:
        return Resultado(_escribir_salida(carpeta), "application/pdf", nombre)

    error = _error_de(_Configurable(devolver), [pdf_de_prueba()], carpeta_trabajo)
    assert error.codigo == "desconocido"


@pytest.mark.parametrize("nombre", ["copia.pdf", "texto-extraido.md", "paginas-1-3.zip"])
def test_acepta_un_nombre_sugerido_valido(
    nombre: str, pdf_de_prueba: CrearPdf, carpeta_trabajo: Path
) -> None:
    def devolver(archivos: list[Path], carpeta: Path) -> Resultado:
        return Resultado(_escribir_salida(carpeta), "application/pdf", nombre)

    resultado = ejecutar_herramienta(
        _Configurable(devolver), [pdf_de_prueba()], carpeta_trabajo, _Opciones()
    )
    assert resultado.nombre_sugerido == nombre


def test_rechaza_una_ruta_relativa(
    pdf_de_prueba: CrearPdf, carpeta_trabajo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Aunque el directorio actual sea la carpeta del trabajo, una ruta relativa no vale.
    monkeypatch.chdir(carpeta_trabajo)

    def devolver(archivos: list[Path], carpeta: Path) -> Resultado:
        _escribir_salida(carpeta)
        return Resultado(Path("salida.pdf"), "application/pdf", "copia.pdf")

    error = _error_de(_Configurable(devolver), [pdf_de_prueba()], carpeta_trabajo)
    assert error.codigo == "desconocido"


def test_devuelve_la_ruta_resuelta(pdf_de_prueba: CrearPdf, carpeta_trabajo: Path) -> None:
    (carpeta_trabajo / "sub").mkdir()

    def devolver(archivos: list[Path], carpeta: Path) -> Resultado:
        _escribir_salida(carpeta)
        return Resultado(carpeta / "sub" / ".." / "salida.pdf", "application/pdf", "copia.pdf")

    resultado = ejecutar_herramienta(
        _Configurable(devolver), [pdf_de_prueba()], carpeta_trabajo, _Opciones()
    )
    assert resultado.ruta == (carpeta_trabajo / "salida.pdf").resolve()
    assert ".." not in resultado.ruta.parts
