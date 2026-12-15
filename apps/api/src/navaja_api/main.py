"""Aplicación FastAPI de Navaja."""

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp

from navaja_api.config import Config, leer_config, retirar_claves_del_entorno
from navaja_api.seguridad.aislamiento import AislamientoNoDisponible
from navaja_api.seguridad.errores import CapturarErrores
from navaja_api.seguridad.proceso import impedir_volcados
from navaja_api.trabajos import rutas as rutas_trabajos
from navaja_api.trabajos.bitacora import configurar_bitacora
from navaja_api.trabajos.estados import CodigoErrorApi
from navaja_api.trabajos.gestor import GestorTrabajos


def exigir_volcados_impedidos(config: Config, impedidos: bool, sistema: str = sys.platform) -> None:
    """En Linux, con alguna clave de IA configurada, la API no arranca si no ha podido marcarse
    como no volcable (`impedir_volcados`).

    Quitar las claves del entorno (`retirar_claves_del_entorno`) no basta: `/proc/<pid>/environ`
    sigue mostrando el bloque original, y solo el no volcable impide que lo lea otro proceso del
    mismo usuario. Mensaje fijo: sin la clave ni nada que venga de fuera.
    """
    if sistema == "linux" and config.ia.con_clave and not impedidos:
        raise AislamientoNoDisponible(
            "No se ha podido marcar el servidor como no volcable y hay claves del proveedor de "
            "IA: su entorno quedaría a la vista de otros procesos del mismo usuario."
        )


_CODIGOS_HTTP: dict[int, CodigoErrorApi] = {
    404: "ruta-no-encontrada",
    405: "metodo-no-admitido",
}


def salud() -> dict[str, str]:
    """Indica que el servidor está en marcha."""
    return {"estado": "ok"}


async def _error_http(_: Request, error: Exception) -> JSONResponse:
    """Los errores de Starlette (ruta o método que no existen) con la misma forma que el resto:
    `{"codigo": ...}`. A este servidor solo llega `/api/*`."""
    assert isinstance(error, HTTPException)
    return JSONResponse(
        {"codigo": _CODIGOS_HTTP.get(error.status_code, "desconocido")},
        status_code=error.status_code,
        headers={**(error.headers or {}), "Cache-Control": "no-store"},
    )


async def _error_interno(_: Request, __: Exception) -> JSONResponse:
    """Lo que responde `ServerErrorMiddleware` ante una excepción sin controlar, en vez de su
    texto en inglés. Después la relanza, y la recoge `CapturarErrores`."""
    return JSONResponse(
        {"codigo": "desconocido"}, status_code=500, headers={"Cache-Control": "no-store"}
    )


class _AppNavaja(FastAPI):
    def build_middleware_stack(self) -> ASGIApp:
        # Por fuera de todo, también de `ServerErrorMiddleware`, que Starlette pone el primero.
        return CapturarErrores(super().build_middleware_stack())


def crear_app(config: Config | None = None) -> FastAPI:
    """Sin `config`, se lee de las variables de entorno al arrancar, no al importar."""

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
        volcados_impedidos = impedir_volcados()
        configurar_bitacora()
        configuracion = config or leer_config()
        exigir_volcados_impedidos(configuracion, volcados_impedidos)
        gestor = GestorTrabajos(configuracion)
        # Ya leídas: que no las hereden los procesos de los trabajos.
        retirar_claves_del_entorno()
        # Borra lo que quedara de otra ejecución y arranca la cola y la limpieza periódica.
        await gestor.iniciar()
        app.state.trabajos = gestor
        try:
            yield
        finally:
            await gestor.detener()

    # Sin documentación automática: sus páginas cargan recursos de terceros.
    app = _AppNavaja(
        title="Navaja API",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=ciclo_de_vida,
        exception_handlers={HTTPException: _error_http, Exception: _error_interno},
    )
    app.get("/api/salud")(salud)
    app.include_router(rutas_trabajos.router)
    return app


app = crear_app()
