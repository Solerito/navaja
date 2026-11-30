"""Cola en memoria: procesos aparte, concurrencia, tiempo máximo y cola llena.

Las funciones que corren en el proceso hijo deben poder importarse allí, y los módulos de
prueba no se pueden (`--import-mode=importlib`): se usan `exec` y funciones de la biblioteca
estándar con `functools.partial`, o el trabajo de verdad (`ejecutar_trabajo`).
"""

import asyncio
import json
import multiprocessing
import operator
import os
import sys
import time
from collections.abc import Callable
from functools import partial
from multiprocessing.connection import wait
from pathlib import Path

import pytest

from navaja_api.herramientas.contrato import Resultado
from navaja_api.trabajos.cola import (
    ColaEnMemoria,
    ColaLlena,
    interpretar_respuesta,
    sentinela_del_proceso,
)
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.proceso import ejecutar_trabajo

CrearPdf = Callable[..., Path]

# Margen amplio: arrancar un proceso con `spawn` tarda bastante más en Windows.
LIMITE_ESPERA_S = 30


def _dormir(segundos: float) -> partial[object]:
    return partial(exec, f"import time; time.sleep({segundos})")


class _Entorno:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.terminados: list[Trabajo] = []
        self._contador = 0

    def cola(
        self, *, simultaneos: int = 1, capacidad: int = 10, tiempo: float = 60
    ) -> ColaEnMemoria:
        return ColaEnMemoria(
            simultaneos=simultaneos,
            capacidad=capacidad,
            tiempo_maximo_s=tiempo,
            al_terminar=self.terminados.append,
        )

    def trabajo(self, funcion: object, *argumentos: object) -> Trabajo:
        self._contador += 1
        carpeta = self.base / f"trabajo-{self._contador}"
        carpeta.mkdir()
        return Trabajo(
            id=f"t{self._contador}",
            carpeta=carpeta,
            funcion=funcion,  # type: ignore[arg-type]
            argumentos=argumentos,
            creado=time.monotonic(),
        )


@pytest.fixture
def entorno(tmp_path: Path) -> _Entorno:
    return _Entorno(tmp_path)


async def _esperar(condicion: Callable[[], bool]) -> None:
    limite = time.monotonic() + LIMITE_ESPERA_S
    while not condicion():
        if time.monotonic() > limite:
            raise AssertionError("La condición no se cumplió a tiempo")
        await asyncio.sleep(0.05)


def test_un_trabajo_de_verdad_termina_con_su_resultado(
    entorno: _Entorno, pdf_de_prueba: CrearPdf
) -> None:
    async def escenario() -> None:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(ejecutar_trabajo, "ejemplo-servidor", (), "", {})
            entrada = trabajo.carpeta / "entrada.pdf"
            entrada.write_bytes(pdf_de_prueba().read_bytes())
            trabajo.argumentos = ("ejemplo-servidor", (str(entrada),), str(trabajo.carpeta), {})
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado in ("terminado", "error"))
        finally:
            await cola.detener()
        assert trabajo.estado == "terminado", trabajo.codigo
        assert isinstance(trabajo.resultado, Resultado)
        assert trabajo.resultado.ruta.is_relative_to(trabajo.carpeta.resolve())
        assert trabajo.resultado.ruta.read_bytes() == entrada.read_bytes()
        assert trabajo.duracion_s is not None
        assert entorno.terminados == [trabajo]
        assert cola.hay_sitio()

    asyncio.run(escenario())


def test_un_error_de_la_herramienta_conserva_su_codigo(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(ejecutar_trabajo)
            entrada = trabajo.carpeta / "entrada.pdf"
            entrada.write_bytes(b"MZ\x90\x00 no es un PDF")
            trabajo.argumentos = ("ejemplo-servidor", (str(entrada),), str(trabajo.carpeta), {})
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado in ("terminado", "error"))
        finally:
            await cola.detener()
        assert (trabajo.estado, trabajo.codigo) == ("error", "no-es-pdf")

    asyncio.run(escenario())


def test_una_excepcion_inesperada_es_desconocido(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(operator.truediv, 1, 0)
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado == "error")
        finally:
            await cola.detener()
        assert trabajo.codigo == "desconocido"

    asyncio.run(escenario())


def test_con_un_simultaneo_el_segundo_espera_en_cola(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola(simultaneos=1)
        await cola.iniciar()
        try:
            primero = entorno.trabajo(_dormir(60))
            segundo = entorno.trabajo(_dormir(60))
            cola.encolar(primero)
            cola.encolar(segundo)
            await _esperar(lambda: primero.estado == "procesando")
            await asyncio.sleep(1)
            assert segundo.estado == "en-cola"
        finally:
            await cola.detener()

    asyncio.run(escenario())


def test_con_dos_simultaneos_corren_a_la_vez_y_el_tercero_espera(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola(simultaneos=2)
        await cola.iniciar()
        try:
            trabajos = [entorno.trabajo(_dormir(60)) for _ in range(3)]
            for trabajo in trabajos:
                cola.encolar(trabajo)
            await _esperar(lambda: [t.estado for t in trabajos[:2]] == ["procesando"] * 2)
            assert len(cola._procesos) == 2
            assert trabajos[2].estado == "en-cola"
        finally:
            await cola.detener()

    asyncio.run(escenario())


def test_al_pasarse_del_tiempo_maximo_se_mata_el_proceso(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola(tiempo=1.5)
        await cola.iniciar()
        try:
            # Si siguiera vivo, a los 4 segundos dejaría un archivo en su carpeta.
            lento = entorno.trabajo(
                partial(exec, "import time; time.sleep(4); open('sigue-vivo', 'w').close()")
            )
            inicio = time.monotonic()
            cola.encolar(lento)
            await _esperar(lambda: lento.estado == "error")
            assert time.monotonic() - inicio < 20
            assert lento.codigo == "tiempo-agotado"
            assert cola._procesos == {}
            assert cola.hay_sitio()

            # El hueco queda libre: el siguiente trabajo se procesa.
            siguiente = entorno.trabajo(operator.truediv, 1, 0)
            cola.encolar(siguiente)
            await _esperar(lambda: siguiente.estado == "error")
            await asyncio.sleep(4)
        finally:
            await cola.detener()
        assert not (lento.carpeta / "sigue-vivo").exists()
        assert entorno.terminados == [lento, siguiente]

    asyncio.run(escenario())


def test_cola_llena(entorno: _Entorno) -> None:
    async def escenario() -> None:
        # Sin iniciar: nadie saca trabajos de la cola.
        cola = entorno.cola(capacidad=2)
        primero, segundo, tercero = (entorno.trabajo(_dormir(1)) for _ in range(3))
        cola.encolar(primero)
        cola.encolar(segundo)
        assert not cola.hay_sitio()
        with pytest.raises(ColaLlena):
            cola.encolar(tercero)
        # Cancelar uno en cola no deja sitio hasta que un trabajador lo saca: si no, crear y
        # cancelar en bucle llenaría la cola de asyncio sin tope.
        cola.cancelar(primero)
        assert not cola.hay_sitio()
        with pytest.raises(ColaLlena):
            cola.encolar(tercero)
        await cola.iniciar()
        try:
            await _esperar(cola.hay_sitio)
            assert cola._pendientes.empty()
            cola.encolar(tercero)
            assert not cola.hay_sitio()
        finally:
            await cola.detener()

    asyncio.run(escenario())


def test_cancelar_mata_el_proceso_en_marcha_sin_avisar(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(_dormir(60))
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado == "procesando" and trabajo.id in cola._procesos)
            cola.cancelar(trabajo)
            await _esperar(lambda: cola._procesos == {})
            assert cola.hay_sitio()
        finally:
            await cola.detener()
        assert entorno.terminados == []

    asyncio.run(escenario())


def test_un_trabajo_cancelado_en_cola_no_se_ejecuta(entorno: _Entorno) -> None:
    async def escenario() -> None:
        cola = entorno.cola()
        trabajo = entorno.trabajo(partial(exec, "open('ejecutado', 'w').close()"))
        cola.encolar(trabajo)
        cola.cancelar(trabajo)
        await cola.iniciar()
        try:
            await asyncio.sleep(1)
        finally:
            await cola.detener()
        assert not (trabajo.carpeta / "ejecutado").exists()
        assert entorno.terminados == []

    asyncio.run(escenario())


def test_los_temporales_del_proceso_y_de_sus_hijos_quedan_en_su_carpeta(
    entorno: _Entorno,
) -> None:
    codigo = (
        "import subprocess, sys, tempfile\n"
        "tempfile.mkstemp(prefix='hijo-')\n"
        "subprocess.run([sys.executable, '-c',"
        " 'import tempfile; tempfile.mkstemp(prefix=\"nieto-\")'], check=True)\n"
    )

    async def escenario() -> None:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, codigo))
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado == "error")
        finally:
            await cola.detener()
        nombres = [ruta.name for ruta in trabajo.carpeta.iterdir()]
        assert any(nombre.startswith("hijo-") for nombre in nombres)
        assert any(nombre.startswith("nieto-") for nombre in nombres)

    asyncio.run(escenario())


# --- Lo que manda el proceso hijo no es de fiar ------------------------------------------------


def _json(datos: object) -> bytes:
    return json.dumps(datos).encode()


@pytest.mark.parametrize(
    "datos",
    [
        None,
        b"no es json",
        _json([1, 2]),
        _json({"codigo": "codigo-inventado"}),
        _json({"codigo": "cola-llena"}),
        _json({"codigo": 3}),
        _json({"ruta": 1, "tipo_mime": "application/pdf", "nombre_sugerido": "a.pdf"}),
        _json({}),
    ],
)
def test_una_respuesta_rara_es_desconocido(datos: bytes | None, tmp_path: Path) -> None:
    assert interpretar_respuesta(datos, tmp_path) == "desconocido"


def test_un_resultado_fuera_de_la_carpeta_es_desconocido(tmp_path: Path) -> None:
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    fuera = tmp_path / "fuera.pdf"
    fuera.write_bytes(b"%PDF-1.4\n")
    datos = _json(
        {"ruta": str(fuera), "tipo_mime": "application/pdf", "nombre_sugerido": "copia.pdf"}
    )
    assert interpretar_respuesta(datos, carpeta) == "desconocido"


def test_un_resultado_valido_se_acepta(tmp_path: Path) -> None:
    salida = tmp_path / "salida.pdf"
    salida.write_bytes(b"%PDF-1.4\n")
    datos = _json(
        {"ruta": str(salida), "tipo_mime": "application/pdf", "nombre_sugerido": "copia.pdf"}
    )
    resultado = interpretar_respuesta(datos, tmp_path)
    assert isinstance(resultado, Resultado)
    assert resultado.ruta == salida.resolve()


def test_un_codigo_de_herramienta_se_conserva(tmp_path: Path) -> None:
    assert interpretar_respuesta(_json({"codigo": "no-es-pdf"}), tmp_path) == "no-es-pdf"


# --- Robustez y aislamiento del proceso ----------------------------------------------------------


def test_si_falla_la_preparacion_del_proceso_el_trabajador_sigue(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def escenario() -> None:
        cola = entorno.cola()
        original = cola._contexto.Pipe
        fallos = []

        def pipe_que_falla_una_vez(*args: object, **kwargs: object) -> object:
            if not fallos:
                fallos.append(1)
                raise OSError("sin descriptores en /ruta/secreta")
            return original(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(cola._contexto, "Pipe", pipe_que_falla_una_vez)
        await cola.iniciar()
        try:
            primero = entorno.trabajo(operator.truediv, 1, 0)
            segundo = entorno.trabajo(partial(exec, "open('hecho', 'w').close()"))
            cola.encolar(primero)
            cola.encolar(segundo)
            await _esperar(lambda: segundo.estado == "error")
        finally:
            await cola.detener()
        assert (primero.estado, primero.codigo) == ("error", "desconocido")
        assert (segundo.carpeta / "hecho").exists()
        assert cola.hay_sitio()

    asyncio.run(escenario())
    assert "Fallo al ejecutar un trabajo." in caplog.text
    assert "secreta" not in caplog.text


def test_el_proceso_y_sus_hijos_no_escriben_en_la_salida(
    entorno: _Entorno, capfd: pytest.CaptureFixture[str]
) -> None:
    codigo = (
        "import os, subprocess, sys, warnings\n"
        "print('MARCA-PRINT')\n"
        "sys.stderr.write('MARCA-STDERR')\n"
        "os.write(1, b'MARCA-FD1')\n"
        "os.write(2, b'MARCA-FD2')\n"
        "warnings.warn('MARCA-AVISO')\n"
        "subprocess.run([sys.executable, '-c',"
        ' \'import sys; print("MARCA-NIETO"); sys.stderr.write("MARCA-NIETO-ERR")\'])\n'
        "open('hecho', 'w').close()\n"
        "raise ValueError('MARCA-TRAZA')\n"
    )

    async def escenario() -> Trabajo:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, codigo))
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado == "error")
        finally:
            await cola.detener()
        return trabajo

    trabajo = asyncio.run(escenario())
    assert (trabajo.carpeta / "hecho").exists()
    salida, errores = capfd.readouterr()
    assert "MARCA" not in salida + errores
    assert "Traceback" not in salida + errores


def test_el_proceso_recibe_un_entorno_minimo(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NAVAJA_SECRETO_DE_PRUEBA", "no-debe-pasar")
    codigo = "import json, os; open('entorno.json', 'w').write(json.dumps(dict(os.environ)))"

    async def escenario() -> Trabajo:
        cola = entorno.cola()
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, codigo))
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado == "error")
        finally:
            await cola.detener()
        return trabajo

    trabajo = asyncio.run(escenario())
    variables = json.loads((trabajo.carpeta / "entorno.json").read_text())
    en_la_carpeta = {"TMPDIR", "TEMP", "TMP", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"}
    # Windows añade alguna por su cuenta al arrancar el proceso; aquí solo se mira el resto.
    permitidas = en_la_carpeta | {"PATH", "LANG", "SYSTEMROOT"}
    assert {nombre.upper() for nombre in variables} - {"COMSPEC"} <= permitidas
    for nombre in en_la_carpeta:
        assert variables[nombre] == str(trabajo.carpeta)
    assert "NAVAJA_SECRETO_DE_PRUEBA" not in variables
    assert "NAVAJA_HERRAMIENTA_EJEMPLO" not in variables


@pytest.mark.skipif(sys.platform != "linux", reason="Los límites del proceso solo van en Linux")
def test_en_linux_el_proceso_tiene_limites(entorno: _Entorno) -> None:
    # Landlock no deja al trabajo leer /proc: `oom_score_adj` se lee desde aquí, mientras vive.
    codigo = (
        "import json, os, resource, time\n"
        "limites = {n: resource.getrlimit(getattr(resource, n))"
        " for n in ('RLIMIT_AS', 'RLIMIT_FSIZE', 'RLIMIT_CPU')}\n"
        "limites['pid'] = os.getpid()\n"
        "open('limites.tmp', 'w').write(json.dumps(limites))\n"
        "os.replace('limites.tmp', 'limites.json')\n"
        "time.sleep(30)\n"
    )

    async def escenario() -> tuple[dict[str, object], str]:
        cola = ColaEnMemoria(
            simultaneos=1,
            capacidad=1,
            tiempo_maximo_s=10,
            memoria_bytes=512 * 1024 * 1024,
            al_terminar=entorno.terminados.append,
        )
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, codigo))
            cola.encolar(trabajo)
            archivo = trabajo.carpeta / "limites.json"
            await _esperar(archivo.exists)
            limites = json.loads(archivo.read_text())
            oom = Path(f"/proc/{limites['pid']}/oom_score_adj").read_text().strip()
            cola.cancelar(trabajo)
        finally:
            await cola.detener()
        return limites, oom

    limites, oom = asyncio.run(escenario())
    assert limites["RLIMIT_AS"] == [512 * 1024 * 1024] * 2
    assert limites["RLIMIT_FSIZE"] == [100 * 1024 * 1024] * 2
    assert limites["RLIMIT_CPU"] == [15, 20]
    assert oom == "1000"


@pytest.mark.skipif(sys.platform != "linux", reason="PR_SET_DUMPABLE solo existe en Linux")
def test_en_linux_el_proceso_no_es_volcable_y_conserva_su_oom(entorno: _Entorno) -> None:
    # PR_GET_DUMPABLE es 3. `oom_score_adj` se escribe antes: si no, la escritura fallaría.
    # Landlock no deja al trabajo leer /proc: `oom_score_adj` se lee desde aquí, mientras vive.
    codigo = (
        "import ctypes, os, time\n"
        "volcable = ctypes.CDLL(None).prctl(3, 0, 0, 0, 0)\n"
        "open('volcable.tmp', 'w').write(f'{volcable} {os.getpid()}')\n"
        "os.replace('volcable.tmp', 'volcable.txt')\n"
        "time.sleep(30)\n"
    )

    async def escenario() -> tuple[str, str]:
        cola = entorno.cola(tiempo=10)
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, codigo))
            cola.encolar(trabajo)
            archivo = trabajo.carpeta / "volcable.txt"
            await _esperar(archivo.exists)
            volcable, pid = archivo.read_text().split()
            oom = Path(f"/proc/{pid}/oom_score_adj").read_text().strip()
            cola.cancelar(trabajo)
        finally:
            await cola.detener()
        return volcable, oom

    assert asyncio.run(escenario()) == ("0", "1000")


@pytest.mark.skipif(sys.platform != "linux", reason="Los límites del proceso solo van en Linux")
def test_en_linux_un_trabajo_que_pide_demasiada_memoria_falla(entorno: _Entorno) -> None:
    async def escenario() -> Trabajo:
        cola = ColaEnMemoria(
            simultaneos=1,
            capacidad=1,
            tiempo_maximo_s=30,
            memoria_bytes=256 * 1024 * 1024,
            al_terminar=entorno.terminados.append,
        )
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, "datos = bytearray(1024 ** 3)"))
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado == "error")
        finally:
            await cola.detener()
        return trabajo

    assert asyncio.run(escenario()).codigo == "desconocido"


@pytest.mark.skipif(sys.platform != "linux", reason="pidfd solo existe en Linux")
def test_un_hijo_que_cierra_sus_descriptores_no_parece_muerto() -> None:
    # Como hace `cerrar_descriptores_heredados`: con `spawn`, el hijo cierra también el extremo
    # de escritura de `proceso.sentinel`, que queda listo aunque el hijo siga vivo. Así acababa
    # cada trabajo en «desconocido» nada más empezar.
    contexto = multiprocessing.get_context("spawn")
    proceso = contexto.Process(
        target=exec, args=("import os, time\nos.closerange(3, 65536)\ntime.sleep(3)\n",)
    )
    proceso.start()
    sentinela = sentinela_del_proceso(proceso)
    try:
        assert sentinela is not None
        assert sentinela != proceso.sentinel
        assert wait([proceso.sentinel], 2), "El sentinel de multiprocessing ya no sirve"
        assert proceso.is_alive()
        assert not wait([sentinela], 0)
        proceso.join(10)
        assert wait([sentinela], 5)
    finally:
        if sentinela is not None:
            os.close(sentinela)
        proceso.kill()
        proceso.join(5)
        proceso.close()


# --- Tiempo máximo de la ficha -------------------------------------------------------------------


def test_el_tiempo_de_la_ficha_manda_sobre_el_del_servidor(entorno: _Entorno) -> None:
    cola = entorno.cola(tiempo=120)
    sin_tiempo = entorno.trabajo(operator.truediv, 1, 1)
    con_tiempo = entorno.trabajo(operator.truediv, 1, 1)
    con_tiempo.tiempo_maximo_s = 240
    assert cola.tiempo_maximo_s(sin_tiempo) == 120
    assert cola.tiempo_maximo_s(con_tiempo) == 240
    # El tope de CPU y el plazo del proceso salen del tiempo de cada trabajo.
    assert cola.limites(sin_tiempo).tiempo_maximo_s == 120
    assert cola.limites(con_tiempo).tiempo_maximo_s == 240
    assert cola.limites(con_tiempo).cpu_s > cola.limites(sin_tiempo).cpu_s > 120


def test_se_mata_al_pasarse_del_tiempo_de_la_ficha(entorno: _Entorno) -> None:
    """Más corto que el del servidor: manda el de la ficha."""

    async def escenario() -> None:
        cola = entorno.cola(tiempo=60)
        await cola.iniciar()
        try:
            lento = entorno.trabajo(_dormir(30))
            lento.tiempo_maximo_s = 1.5
            inicio = time.monotonic()
            cola.encolar(lento)
            await _esperar(lambda: lento.estado == "error")
            assert lento.codigo == "tiempo-agotado"
            assert time.monotonic() - inicio < 20
        finally:
            await cola.detener()

    asyncio.run(escenario())


def test_con_mas_tiempo_en_la_ficha_no_se_mata_al_del_servidor(entorno: _Entorno) -> None:
    """Más largo que el del servidor: el trabajo pasa del tiempo del servidor y termina."""

    async def escenario() -> None:
        cola = entorno.cola(tiempo=1)
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(
                partial(exec, "import time; time.sleep(3); open('termina', 'w').close()")
            )
            trabajo.tiempo_maximo_s = 60
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado in ("terminado", "error"))
            # `exec` devuelve `None`, que no es un resultado: lo que importa es que no se mató.
            assert trabajo.codigo != "tiempo-agotado"
            assert (trabajo.carpeta / "termina").exists()
        finally:
            await cola.detener()

    asyncio.run(escenario())


def test_el_plazo_del_proceso_sale_del_tiempo_de_la_ficha(entorno: _Entorno) -> None:
    """`tiempo_restante` en el proceso del trabajo cuenta desde el tiempo de la ficha."""
    codigo = (
        "from navaja_api.herramientas.plazo import tiempo_restante\n"
        "open('plazo.tmp', 'w').write(str(tiempo_restante()))\n"
        "import os; os.replace('plazo.tmp', 'plazo.txt')\n"
    )

    async def escenario() -> float:
        cola = entorno.cola(tiempo=120)
        await cola.iniciar()
        try:
            trabajo = entorno.trabajo(partial(exec, codigo))
            trabajo.tiempo_maximo_s = 240
            cola.encolar(trabajo)
            await _esperar(lambda: trabajo.estado in ("terminado", "error"))
            return float((trabajo.carpeta / "plazo.txt").read_text())
        finally:
            await cola.detener()

    restante = asyncio.run(escenario())
    assert 200 < restante <= 240
