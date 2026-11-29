"""Los trabajos en memoria: creación, consulta, borrado y limpieza periódica.

Todo se llama desde el bucle de eventos (rutas `async` y tareas de asyncio), así que los
diccionarios no necesitan cerrojos.

Lleva además un presupuesto de bytes para que la carpeta de trabajos (un tmpfs de tamaño fijo)
no se llene: cada subida aparta el tamaño máximo al empezar, se ajusta a lo recibido al acabar,
suma el resultado al terminar y lo devuelve todo al borrarse.

Y no admite un trabajo que caducaría antes de terminar: la caducidad cuenta desde la subida, y
un trabajo espera a que acaben los que tiene delante en la cola. Si lo que queda por procesar
(el tiempo máximo de cada trabajo en cola y lo que les queda a los que se procesan), repartido
entre los trabajos simultáneos, más el tiempo máximo del nuevo, lo que ya lleva desde la subida y
`MARGEN_DESCARGA_S` pasa de la caducidad, se rechaza con `cola-llena`. Se mira al empezar la
subida y otra vez al terminarla (`encolar`), ya con lo que ha tardado: la cola ordena por el
final de la subida, así que las otras subidas en curso no cuentan (unas subidas lentas no
bloquean a las demás herramientas), y la que acabe antes pasa delante.
"""

import asyncio
import contextlib
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from navaja_api.config import Config
from navaja_api.herramientas.contrato import Herramienta
from navaja_api.seguridad.aislamiento import (
    ABI_ALCANCE,
    ABI_RED,
    AislamientoNoDisponible,
    carpeta_al_alcance_de_los_trabajos,
    hay_filtro_seccomp,
    version_landlock,
)
from navaja_api.trabajos.bitacora import registrar_trabajo, registro
from navaja_api.trabajos.cola import Cola, ColaEnMemoria, ColaLlena
from navaja_api.trabajos.estados import Trabajo
from navaja_api.trabajos.limpieza import (
    borrar_carpeta,
    carpetas_de_trabajos,
    comprobar_carpeta_trabajos,
    nuevo_id,
    vaciar_carpeta_trabajos,
)
from navaja_api.trabajos.proceso import ejecutar_trabajo

# Nombre fijo y generado por el servidor: el del usuario ni siquiera llega.
NOMBRE_ENTRADA = "entrada.pdf"
# Lo que se deja, como poco, para descargar el resultado antes de que caduque.
MARGEN_DESCARGA_S = 60


class ReservaCaducada(Exception):
    """La subida ha terminado cuando su reserva ya se había borrado."""


class GestorTrabajos:
    def __init__(self, config: Config, *, reloj: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self._reloj = reloj
        self._trabajos: dict[str, Trabajo] = {}
        # Carpetas creadas para una subida que aún no ha terminado: id → momento de creación.
        self._reservas: dict[str, float] = {}
        # Bytes apartados por cada reserva o trabajo.
        self._bytes: dict[str, int] = {}
        self._cola: Cola = ColaEnMemoria(
            simultaneos=config.simultaneos,
            capacidad=config.capacidad_cola,
            tiempo_maximo_s=config.tiempo_maximo_s,
            memoria_bytes=config.memoria_trabajo_bytes,
            exigir_landlock=not config.permitir_sin_landlock,
            al_terminar=self._al_terminar,
            reloj=reloj,
        )
        self._limpieza: asyncio.Task[None] | None = None

    @property
    def base(self) -> Path:
        return self.config.carpeta_trabajos

    @property
    def bytes_apartados(self) -> int:
        return sum(self._bytes.values())

    def preparar_carpeta(self) -> None:
        """Crea la carpeta de trabajos si falta, comprueba que es propia y cerrada (si no,
        lanza `CarpetaInsegura` y el servidor no arranca) y borra lo que quedara de otra
        ejecución."""
        if not os.path.lexists(self.base):
            self.base.mkdir(parents=True, mode=0o700)
            # La máscara del proceso podría haber quitado algún permiso propio.
            self.base.chmod(0o700)
        comprobar_carpeta_trabajos(self.base)
        vaciar_carpeta_trabajos(self.base)

    def comprobar_aislamiento(self) -> None:
        """En Linux, comprueba al arrancar lo que el aislamiento de los trabajos necesita.

        - Sin Landlock en el kernel, con una ABI menor que `ABI_ALCANCE` (6, la que impide
          mandar señales al servidor) o sin filtro de seccomp para esta arquitectura, lanza
          `AislamientoNoDisponible` y la API no arranca, salvo con `permitir_sin_landlock`:
          entonces avisa de lo que falta (sin red con ABI < 4, sin señales con ABI < 6, sin
          seccomp) y sigue.
        - Si la carpeta de trabajos cae dentro de una ruta que los trabajos pueden leer, no
          arranca: cada trabajo podría leer las carpetas de los demás.
        - Registra siempre la versión (ABI) de Landlock.

        Mensajes fijos: ni rutas ni nada que venga de fuera.
        """
        if sys.platform != "linux":
            return
        if carpeta_al_alcance_de_los_trabajos(self.base):
            raise AislamientoNoDisponible(
                "La carpeta de trabajos está dentro de una ruta que los trabajos pueden leer."
            )
        abi = version_landlock()
        registro.info("Landlock: ABI %d.", abi)
        if abi == 0:
            if not self.config.permitir_sin_landlock:
                raise AislamientoNoDisponible(
                    "El kernel no tiene Landlock y los trabajos no se aislarían entre sí. "
                    "Para arrancar igualmente: NAVAJA_PERMITIR_SIN_LANDLOCK=1."
                )
            registro.warning("Sin Landlock: los trabajos no están aislados entre sí.")
        elif abi < ABI_ALCANCE and not self.config.permitir_sin_landlock:
            raise AislamientoNoDisponible(
                "El Landlock del kernel es anterior a la ABI 6 y los trabajos podrían mandar "
                "señales al servidor. Para arrancar igualmente: NAVAJA_PERMITIR_SIN_LANDLOCK=1."
            )
        else:
            if abi < ABI_RED:
                registro.warning("Landlock sin red: los trabajos pueden abrir conexiones TCP.")
            if abi < ABI_ALCANCE:
                registro.warning(
                    "Landlock sin señales: los trabajos pueden mandar señales al servidor."
                )
        if not hay_filtro_seccomp():
            if not self.config.permitir_sin_landlock:
                raise AislamientoNoDisponible(
                    "No hay filtro de seccomp para esta arquitectura y los trabajos podrían abrir "
                    "sockets. Para arrancar igualmente: NAVAJA_PERMITIR_SIN_LANDLOCK=1."
                )
            registro.warning(
                "Sin filtro de seccomp en esta arquitectura: los trabajos pueden abrir sockets, "
                "vigilar la carpeta de trabajos y salir de su grupo de procesos."
            )

    async def iniciar(self) -> None:
        self.comprobar_aislamiento()
        self.preparar_carpeta()
        await self._cola.iniciar()
        self._limpieza = asyncio.create_task(self._limpiar_periodicamente())

    async def detener(self) -> None:
        if self._limpieza is not None:
            self._limpieza.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._limpieza
            self._limpieza = None
        await self._cola.detener()
        self._trabajos.clear()
        self._reservas.clear()
        self._bytes.clear()
        vaciar_carpeta_trabajos(self.base)

    def hay_sitio(self) -> bool:
        """Las subidas en curso cuentan como trabajos de la cola."""
        return self._cola.ocupados() + len(self._reservas) < self.config.capacidad_cola

    def tiempo_maximo_s(self, tiempo_de_la_ficha: float | None) -> float:
        """El tiempo máximo de un trabajo: el de la ficha si lo pone; si no, el del servidor
        (como `ColaEnMemoria.tiempo_maximo_s`)."""
        return self.config.tiempo_maximo_s if tiempo_de_la_ficha is None else tiempo_de_la_ficha

    def segundos_pendientes(self) -> float:
        """Lo que, como mucho, queda por procesar en la cola: el tiempo máximo de cada trabajo
        en cola y lo que les queda a los que se están procesando. Las subidas en curso no
        cuentan: entran en la cola al terminar."""
        ahora = self._reloj()
        pendientes = 0.0
        for trabajo in self._trabajos.values():
            if trabajo.cancelado or trabajo.estado not in ("en-cola", "procesando"):
                continue
            tiempo = self.tiempo_maximo_s(trabajo.tiempo_maximo_s)
            if trabajo.estado == "procesando" and trabajo.iniciado is not None:
                tiempo = max(tiempo - (ahora - trabajo.iniciado), 0.0)
            pendientes += tiempo
        return pendientes

    def caduca_antes_de_terminar(self, tiempo_maximo_s: float, transcurrido_s: float = 0) -> bool:
        """Si un trabajo de `tiempo_maximo_s` que ya lleva `transcurrido_s` desde que empezó su
        subida podría caducar antes de terminar y de que dé tiempo a descargarlo, esperando
        detrás de lo que hay en la cola."""
        espera = self.segundos_pendientes() / self.config.simultaneos
        total = transcurrido_s + espera + tiempo_maximo_s + MARGEN_DESCARGA_S
        return total > self.config.caducidad_s

    def reservar(
        self, limite_bytes: int, tiempo_de_la_ficha: float | None = None
    ) -> tuple[str, Path]:
        """Aparta sitio para una subida de hasta `limite_bytes` y crea su carpeta.
        `tiempo_de_la_ficha` es el tiempo máximo que pone la ficha de la herramienta, si lo pone.

        Lanza `ColaLlena` si no cabe en la cola o en el presupuesto, o si el trabajo podría
        caducar antes de terminar con lo que ya hay en la cola (`caduca_antes_de_terminar`), y
        `OSError` si no se puede crear la carpeta. Devuelve el id y la ruta de la entrada.
        """
        tiempo = self.tiempo_maximo_s(tiempo_de_la_ficha)
        if (
            not self.hay_sitio()
            or self.bytes_apartados + limite_bytes > self.config.presupuesto_bytes
            or self.caduca_antes_de_terminar(tiempo)
        ):
            raise ColaLlena
        id_trabajo = nuevo_id()
        # Se apunta antes de crear la carpeta para que la limpieza no la tome por huérfana.
        self._reservas[id_trabajo] = self._reloj()
        self._bytes[id_trabajo] = limite_bytes
        try:
            (self.base / id_trabajo).mkdir(mode=0o700)
        except BaseException:
            self.liberar(id_trabajo)
            raise
        return id_trabajo, self.base / id_trabajo / NOMBRE_ENTRADA

    def liberar(self, id_trabajo: str) -> None:
        """Deshace una reserva: la subida ha fallado o no cabe en la cola."""
        self._reservas.pop(id_trabajo, None)
        if id_trabajo not in self._trabajos:
            self._bytes.pop(id_trabajo, None)
            borrar_carpeta(self.base / id_trabajo)

    def encolar(
        self,
        id_trabajo: str,
        herramienta: Herramienta[Any],
        tamano_bytes: int,
        opciones: dict[str, object],
    ) -> Trabajo:
        """Convierte la reserva en un trabajo en cola.

        Lanza `ReservaCaducada` si la reserva ya no existe y `ColaLlena` si no cabe: en la cola o
        en el tiempo, porque con lo que ha tardado la subida y lo que tiene delante caducaría
        antes de terminar (`caduca_antes_de_terminar`). Con `ColaLlena`, quien llama libera la
        reserva (`liberar`).
        """
        creado = self._reservas.get(id_trabajo)
        if creado is None:
            raise ReservaCaducada
        tiempo = self.tiempo_maximo_s(herramienta.ficha.limites.tiempo_maximo_s)
        if self.caduca_antes_de_terminar(tiempo, self._reloj() - creado):
            raise ColaLlena
        carpeta = self.base / id_trabajo
        trabajo = Trabajo(
            id=id_trabajo,
            carpeta=carpeta,
            funcion=ejecutar_trabajo,
            argumentos=(
                herramienta.ficha.id,
                (str(carpeta / NOMBRE_ENTRADA),),
                str(carpeta),
                opciones,
            ),
            creado=creado,
            herramienta=herramienta.ficha.id,
            donde=herramienta.ficha.donde,
            tamano_bytes=tamano_bytes,
            tiempo_maximo_s=herramienta.ficha.limites.tiempo_maximo_s,
        )
        # La reserva deja su hueco a la cola justo antes de ocuparlo el trabajo.
        del self._reservas[id_trabajo]
        try:
            self._cola.encolar(trabajo)
        except BaseException:
            self._bytes.pop(id_trabajo, None)
            borrar_carpeta(carpeta)
            raise
        self._trabajos[id_trabajo] = trabajo
        self._bytes[id_trabajo] = tamano_bytes
        return trabajo

    def obtener(self, id_trabajo: str) -> Trabajo | None:
        return self._trabajos.get(id_trabajo)

    def borrar(self, id_trabajo: str) -> None:
        """Olvida el trabajo, para su proceso si sigue en marcha y borra su carpeta."""
        trabajo = self._trabajos.pop(id_trabajo, None)
        if trabajo is None:
            return
        self._bytes.pop(id_trabajo, None)
        self._cola.cancelar(trabajo)
        borrar_carpeta(trabajo.carpeta)

    def _al_terminar(self, trabajo: Trabajo) -> None:
        registrar_trabajo(
            herramienta=trabajo.herramienta,
            tamano_bytes=trabajo.tamano_bytes,
            paginas=trabajo.paginas,
            duracion_s=trabajo.duracion_s,
            resultado=trabajo.codigo or trabajo.estado,
        )
        if trabajo.estado == "error" or trabajo.resultado is None:
            # Sin esperar a la caducidad. El trabajo se queda para que la web vea el código.
            borrar_carpeta(trabajo.carpeta)
            self._bytes[trabajo.id] = 0
            return
        # La entrada ya no hace falta: solo queda el resultado.
        entrada = trabajo.carpeta / NOMBRE_ENTRADA
        if entrada != trabajo.resultado.ruta:
            with contextlib.suppress(OSError):
                entrada.unlink(missing_ok=True)
        try:
            self._bytes[trabajo.id] = trabajo.resultado.ruta.stat().st_size
        except OSError:
            self._bytes[trabajo.id] = 0

    def limpiar_caducados(self) -> None:
        """Borra lo caducado, lo que quedó de un trabajo con error y las carpetas huérfanas."""
        ahora = self._reloj()
        caducidad = self.config.caducidad_s
        for id_trabajo, trabajo in list(self._trabajos.items()):
            if ahora - trabajo.creado >= caducidad:
                self.borrar(id_trabajo)
            elif trabajo.estado == "error" and trabajo.carpeta.exists():
                borrar_carpeta(trabajo.carpeta)
        for id_trabajo, creado in list(self._reservas.items()):
            if ahora - creado >= caducidad:
                self.liberar(id_trabajo)
        for carpeta in carpetas_de_trabajos(self.base):
            if carpeta.name not in self._trabajos and carpeta.name not in self._reservas:
                borrar_carpeta(carpeta)

    async def _limpiar_periodicamente(self) -> None:
        while True:
            await asyncio.sleep(self.config.intervalo_limpieza_s)
            try:
                self.limpiar_caducados()
            except Exception:
                # Mensaje fijo: la excepción podría llevar rutas.
                registro.error("Fallo en la limpieza de trabajos.")
