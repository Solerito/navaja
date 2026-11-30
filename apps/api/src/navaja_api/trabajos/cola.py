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
from navaja_api.herramientas.tipos import Aviso
from navaja_api.seguridad.aislamiento import matar_descendientes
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
    """Mata el proceso, a todos sus descendientes y, en POSIX, todo su grupo.

    - En Linux, primero los descendientes, buscándolos en /proc: el proceso es su subreaper y
      los huérfanos (también los que hayan hecho `setsid()`) cuelgan de él mientras vive. Por
      eso se llama antes de esperar al proceso con `join`, nunca después.
    - El hijo crea su grupo con `os.setsid()` al arrancar, así que el grupo se llama como su
      pid. Si aún no lo ha creado, `killpg` no encuentra nada y basta con matar al hijo.
    """
    if proceso.pid is None:
        return
    matar_descendientes(proceso.pid)
    if hasattr(os, "killpg"):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proceso.pid, signal.SIGKILL)
    with contextlib.suppress(ValueError):
        if proceso.is_alive():
            proceso.kill()


def sentinela_del_proceso(proceso: BaseProcess) -> int | None:
    """Algo que se puede esperar con `wait` y que está listo cuando el proceso termina.

    En POSIX no vale `proceso.sentinel`: con `spawn` es una tubería cuyo extremo de escritura
    hereda el hijo, y el hijo lo cierra al arrancar (`cerrar_descriptores_heredados`), así que
    el padre lo daría por muerto nada más empezar. En Linux se usa un pidfd, que no depende de
    nada que el hijo pueda cerrar. Sin pidfd (`None`) basta la tubería de respuesta: el hijo
    tiene el único extremo de escritura y se cierra al morir. En Windows, el `sentinel` es el
    handle del proceso. Un pidfd lo cierra quien lo pide.
    """
    if os.name != "posix":
        return proceso.sentinel
    if hasattr(os, "pidfd_open") and proceso.pid is not None:
        with contextlib.suppress(OSError):
            return os.pidfd_open(proceso.pid)
    return None


def _esperar_respuesta(
    receptor: Connection, sentinela: int | None, limite_s: float
) -> bytes | object | None:
    """Espera la respuesta del proceso o su final. Se ejecuta en un hilo para no parar el bucle.

    Se espera también al final del proceso y no solo a la tubería: en Windows, si se mata al
    hijo antes de que recoja su extremo, el padre conserva una copia y nunca vería el cierre.
    """
    esperados: list[Connection | int] = [receptor]
    if sentinela is not None:
        esperados.append(sentinela)
    if not wait(esperados, limite_s):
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
    ruta, tipo_mime, nombre, aviso = (
        mensaje.get("ruta"),
        mensaje.get("tipo_mime"),
        mensaje.get("nombre_sugerido"),
        mensaje.get("aviso"),
    )
    if not (isinstance(ruta, str) and isinstance(tipo_mime, str) and isinstance(nombre, str)):
        return "desconocido"
    # El aviso lo comprueba `comprobar_resultado`, como el resto del resultado.
    try:
        return comprobar_resultado(
            Resultado(Path(ruta), tipo_mime, nombre, cast(Aviso | None, aviso)),
            carpeta.resolve(),
        )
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
        exigir_landlock: bool = True,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._memoria_bytes = memoria_bytes
        self._exigir_landlock = exigir_landlock
        self._simultaneos = simultaneos
        self._capacidad = capacidad
        self._tiempo_maximo_s = tiempo_maximo_s
        self._al_terminar = al_terminar
        self._reloj = reloj
        self._contexto = multiprocessing.get_context("spawn")
        self._pendientes: asyncio.Queue[Trabajo] = asyncio.Queue()
        # En cola o procesándose. Un cancelado que sigue en `_pendientes` cuenta hasta que un
        # trabajador lo saca: si no, crear y cancelar en bucle haría crecer la cola sin tope.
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
            # Sigue en la cola de asyncio: deja su hueco cuando el trabajador lo saque.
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
                self._ocupados -= 1
                continue
            trabajo.estado = "procesando"
            inicio = self._reloj()
            trabajo.iniciado = inicio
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

    def tiempo_maximo_s(self, trabajo: Trabajo) -> float:
        """El tiempo máximo del trabajo: el de la ficha de su herramienta si lo pone; si no, el
        del servidor (`NAVAJA_TIEMPO_MAXIMO_S`)."""
        if trabajo.tiempo_maximo_s is not None:
            return trabajo.tiempo_maximo_s
        return self._tiempo_maximo_s

    def limites(self, trabajo: Trabajo) -> LimitesProceso:
        """Los límites del proceso del trabajo; el de CPU y el plazo salen de su tiempo."""
        return LimitesProceso.para(
            self._memoria_bytes,
            self.tiempo_maximo_s(trabajo),
            exigir_landlock=self._exigir_landlock,
        )

    async def _ejecutar(self, trabajo: Trabajo) -> Resultado | CodigoErrorApi:
        tiempo_maximo_s = self.tiempo_maximo_s(trabajo)
        receptor, emisor = self._contexto.Pipe(duplex=False)
        proceso = self._contexto.Process(
            target=proceso_hijo,
            args=(
                emisor,
                str(trabajo.carpeta),
                trabajo.funcion,
                trabajo.argumentos,
                self.limites(trabajo),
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
        sentinela = sentinela_del_proceso(proceso)
        try:
            datos = await asyncio.to_thread(
                _esperar_respuesta, receptor, sentinela, tiempo_maximo_s
            )
        finally:
            if os.name == "posix" and sentinela is not None:
                os.close(sentinela)
            try:
                # Siempre, y antes de `join`: al responder, el proceso espera a que lo maten
                # para que sus descendientes sigan colgando de él. También al pasarse del
                # tiempo, al cancelar o al apagar el servidor. Así no queda vivo ningún
                # programa que lanzara.
                matar(proceso)
                # En un hilo, como las otras esperas: `join` bloquearía el bucle de eventos.
                await asyncio.to_thread(proceso.join, 5)
            finally:
                # También si cancelan esta espera (al apagar): el orden no cambia.
                self._procesos.pop(trabajo.id, None)
                receptor.close()
                with contextlib.suppress(ValueError):
                    proceso.close()
        return interpretar_respuesta(datos, trabajo.carpeta)
