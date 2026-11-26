"""Cola de trabajos en memoria, detrás de una interfaz para poder cambiarla sin tocar el resto.

Cada trabajo corre en un proceso aparte (contexto `spawn`: arranca limpio, sin heredar la
memoria del servidor) con un tiempo máximo; al pasarse, se mata con todo su grupo de procesos.
"""

import asyncio
import contextlib
import json
import logging
import multiprocessing
import os
import signal
import time
from collections.abc import Callable
from multiprocessing.connection import Connection, wait
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Final, Protocol, cast

from navaja_api.config import MEMORIA_TRABAJO_MB_POR_DEFECTO, MIB
from navaja_api.herramientas.contrato import ErrorHerramienta, Resultado, comprobar_resultado
from navaja_api.trabajos.estados import CODIGOS_HERRAMIENTA, CodigoErrorApi, Trabajo
from navaja_api.trabajos.proceso import LimitesProceso, proceso_hijo

_registro = logging.getLogger("navaja.trabajos")

# La respuesta del proceso es un JSON pequeño; lo que pase de aquí no se lee.
_RESPUESTA_MAXIMA = 64 * 1024
_TIEMPO_AGOTADO: Final = object()

AlTerminar = Callable[[Trabajo], None]


class ColaLlena(Exception):
    """No caben más trabajos en cola o procesándose."""


class Cola(Protocol):
    def hay_sitio(self) -> bool: ...

    def ocupados(self) -> int:
        """Trabajos en cola o procesándose."""
        ...

    def encolar(self, trabajo: Trabajo) -> None:
        """Añade el trabajo o lanza `ColaLlena`."""
        ...

    def cancelar(self, trabajo: Trabajo) -> None:
        """Lo saca de la cola o mata su proceso. No llama a `al_terminar`."""
        ...

    async def iniciar(self) -> None: ...

    async def detener(self) -> None: ...


def matar(proceso: BaseProcess) -> None:
    """Mata el proceso y, en POSIX, todo su grupo (los programas que haya lanzado).

    El hijo crea su grupo con `os.setsid()` al arrancar, así que el grupo se llama como su pid.
    Si aún no lo ha creado, `killpg` no encuentra nada y basta con matar al hijo.
    """
    if proceso.pid is None:
        return
    if hasattr(os, "killpg"):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proceso.pid, signal.SIGKILL)
    with contextlib.suppress(ValueError):
        if proceso.is_alive():
            proceso.kill()


def _esperar_respuesta(
    receptor: Connection, sentinela: int, limite_s: float
) -> bytes | object | None:
    """Espera la respuesta del proceso o su final. Se ejecuta en un hilo para no parar el bucle.

    Se espera también al final del proceso y no solo a la tubería: en Windows, si se mata al
    hijo antes de que recoja su extremo, el padre conserva una copia y nunca vería el cierre.
    """
    if not wait([receptor, sentinela], limite_s):
        return _TIEMPO_AGOTADO
    # Si ha terminado, lo que mandara antes de salir ya está en la tubería.
    if not receptor.poll(0):
        return None
    try:
        return receptor.recv_bytes(_RESPUESTA_MAXIMA)
    except (EOFError, OSError):
        # El proceso murió sin responder (lo han matado o se ha caído).
        return None


def interpretar_respuesta(
    datos: bytes | object | None, carpeta: Path
) -> Resultado | CodigoErrorApi:
    """Traduce lo que manda el proceso. Todo lo que no encaja es «desconocido»."""
    if datos is _TIEMPO_AGOTADO:
        return "tiempo-agotado"
    if not isinstance(datos, bytes):
        return "desconocido"
    try:
        mensaje = json.loads(datos)
    except ValueError:
        return "desconocido"
    if not isinstance(mensaje, dict):
        return "desconocido"
    if "codigo" in mensaje:
        codigo = mensaje["codigo"]
        if isinstance(codigo, str) and codigo in CODIGOS_HERRAMIENTA:
            return cast(CodigoErrorApi, codigo)
        return "desconocido"
    ruta, tipo_mime, nombre = (
        mensaje.get("ruta"),
        mensaje.get("tipo_mime"),
        mensaje.get("nombre_sugerido"),
    )
    if not (isinstance(ruta, str) and isinstance(tipo_mime, str) and isinstance(nombre, str)):
        return "desconocido"
    try:
        return comprobar_resultado(Resultado(Path(ruta), tipo_mime, nombre), carpeta.resolve())
    except (ErrorHerramienta, OSError, ValueError):
        return "desconocido"


class ColaEnMemoria:
    """Como mucho `simultaneos` procesos a la vez y `capacidad` trabajos sin terminar."""

    def __init__(
        self,
        *,
        simultaneos: int,
        capacidad: int,
        tiempo_maximo_s: float,
        al_terminar: AlTerminar,
        memoria_bytes: int = MEMORIA_TRABAJO_MB_POR_DEFECTO * MIB,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limites = LimitesProceso.para(memoria_bytes, tiempo_maximo_s)
        self._simultaneos = simultaneos
        self._capacidad = capacidad
        self._tiempo_maximo_s = tiempo_maximo_s
        self._al_terminar = al_terminar
        self._reloj = reloj
        self._contexto = multiprocessing.get_context("spawn")
        self._pendientes: asyncio.Queue[Trabajo] = asyncio.Queue()
        # En cola o procesándose, sin contar los cancelados.
        self._ocupados = 0
        self._procesos: dict[str, BaseProcess] = {}
        self._trabajadores: list[asyncio.Task[None]] = []

    def hay_sitio(self) -> bool:
        return self._ocupados < self._capacidad

    def ocupados(self) -> int:
        return self._ocupados

    def encolar(self, trabajo: Trabajo) -> None:
        if not self.hay_sitio():
            raise ColaLlena
        trabajo.estado = "en-cola"
        self._ocupados += 1
        self._pendientes.put_nowait(trabajo)

    def cancelar(self, trabajo: Trabajo) -> None:
        if trabajo.cancelado or trabajo.estado not in ("en-cola", "procesando"):
            return
        trabajo.cancelado = True
        if trabajo.estado == "en-cola":
            # Sigue en la cola de asyncio; el trabajador lo saltará sin contarlo.
            self._ocupados -= 1
            return
        proceso = self._procesos.get(trabajo.id)
        if proceso is not None:
            matar(proceso)

    async def iniciar(self) -> None:
        if self._trabajadores:
            return
        self._trabajadores = [
            asyncio.create_task(self._trabajador()) for _ in range(self._simultaneos)
        ]

    async def detener(self) -> None:
        for proceso in list(self._procesos.values()):
            matar(proceso)
        for tarea in self._trabajadores:
            tarea.cancel()
        await asyncio.gather(*self._trabajadores, return_exceptions=True)
        self._trabajadores = []

    async def _trabajador(self) -> None:
        while True:
            trabajo = await self._pendientes.get()
            if trabajo.cancelado:
                continue
            trabajo.estado = "procesando"
            inicio = self._reloj()
            try:
                respuesta = await self._ejecutar(trabajo)
            except Exception:
                # El trabajador no puede morir: sin él, la cola dejaría de avanzar.
                _registro.error("Fallo al ejecutar un trabajo.")
                respuesta = "desconocido"
            finally:
                self._ocupados -= 1
                trabajo.duracion_s = self._reloj() - inicio
            if trabajo.cancelado:
                continue
            if isinstance(respuesta, Resultado):
                trabajo.resultado = respuesta
                trabajo.estado = "terminado"
            else:
                trabajo.codigo = respuesta
                trabajo.estado = "error"
            try:
                self._al_terminar(trabajo)
            except Exception:
                # Un fallo aquí no debe parar al trabajador. Mensaje fijo, sin la excepción.
                _registro.error("Fallo al cerrar un trabajo.")

    async def _ejecutar(self, trabajo: Trabajo) -> Resultado | CodigoErrorApi:
        receptor, emisor = self._contexto.Pipe(duplex=False)
        proceso = self._contexto.Process(
            target=proceso_hijo,
            args=(
                emisor,
                str(trabajo.carpeta),
                trabajo.funcion,
                trabajo.argumentos,
                self._limites,
            ),
            daemon=True,
        )
        try:
            proceso.start()
        except Exception:
            receptor.close()
            emisor.close()
            return "desconocido"
        # Sin cerrar aquí el extremo de escritura, el lector nunca vería que el hijo ha muerto.
        emisor.close()
        self._procesos[trabajo.id] = proceso
        try:
            datos = await asyncio.to_thread(
                _esperar_respuesta, receptor, proceso.sentinel, self._tiempo_maximo_s
            )
            if datos is not _TIEMPO_AGOTADO:
                # Ha respondido o ha muerto: se le deja terminar solo.
                await asyncio.to_thread(proceso.join, 5)
        finally:
            # Al pasarse del tiempo, al cancelar o al apagar el servidor. También si ha acabado
            # bien: así no queda ningún programa que lanzara y siguiera vivo.
            matar(proceso)
            try:
                # En un hilo, como las otras esperas: `join` bloquearía el bucle de eventos.
                await asyncio.to_thread(proceso.join, 5)
            finally:
                # También si cancelan esta espera (al apagar): el orden no cambia.
                self._procesos.pop(trabajo.id, None)
                receptor.close()
                with contextlib.suppress(ValueError):
                    proceso.close()
        return interpretar_respuesta(datos, trabajo.carpeta)
