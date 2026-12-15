"""Rutas `/api/trabajos`: crear un trabajo, consultar su estado y descargar el resultado.

Crear: `POST /api/trabajos?herramienta=<id>` con el PDF como cuerpo, tal cual,
`Content-Type: application/pdf` y, si hacen falta, las opciones como objeto JSON en la cabecera
`X-Navaja-Opciones` (en ASCII; lo demás, con escapes `\\uXXXX`). Un trabajo lleva un solo
archivo: las herramientas de servidor previstas (comprimir y Markdown) reciben uno. Una
herramienta que pidiera varios fallaría con `sin-archivos` hasta que esta ruta admita más.

Los errores son siempre `{"codigo": "<kebab-case>"}`: nunca rutas, nombres ni mensajes de
excepciones.
"""

import asyncio
import json
from collections.abc import Callable
from os import PathLike
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.requests import ClientDisconnect
from starlette.types import Receive, Scope, Send

from navaja_api.herramientas.contrato import Herramienta
from navaja_api.herramientas.registro import obtener as obtener_herramienta
from navaja_api.trabajos.bitacora import registrar_trabajo
from navaja_api.trabajos.cola import ColaLlena
from navaja_api.trabajos.estados import CodigoErrorApi, Trabajo
from navaja_api.trabajos.gestor import GestorTrabajos, ReservaCaducada
from navaja_api.trabajos.limpieza import es_id
from navaja_api.trabajos.subida import SubidaDemasiadoGrande, guardar_subida

router = APIRouter(prefix="/api/trabajos")

CABECERA_OPCIONES = "x-navaja-opciones"
# Las opciones son unas pocas claves con valores cortos.
_OPCIONES_MAXIMAS = 2048
_SIN_CACHE = {"Cache-Control": "no-store"}


def _error(estado: int, codigo: CodigoErrorApi) -> JSONResponse:
    return JSONResponse({"codigo": codigo}, status_code=estado, headers=_SIN_CACHE)


def _gestor(request: Request) -> GestorTrabajos:
    return request.app.state.trabajos


def _leer_opciones(texto: str | None) -> dict[str, object] | None:
    """El JSON de las opciones si es un objeto; si no, `None`. Se validan en el proceso del
    trabajo, dentro de `ejecutar_herramienta`."""
    if texto is None:
        return {}
    if len(texto) > _OPCIONES_MAXIMAS:
        return None
    try:
        valor = json.loads(texto)
    except (ValueError, RecursionError):
        return None
    return valor if isinstance(valor, dict) else None


def _tamano_declarado(request: Request) -> int | None:
    try:
        return int(request.headers["content-length"])
    except (KeyError, ValueError):
        return None


def _rechazo(
    herramienta: Herramienta[Any], tamano: int, estado: int, codigo: CodigoErrorApi
) -> JSONResponse:
    registrar_trabajo(
        herramienta=herramienta.ficha.id,
        tamano_bytes=tamano,
        paginas=None,
        duracion_s=None,
        resultado=codigo,
    )
    return _error(estado, codigo)


@router.post("")
async def crear_trabajo(request: Request) -> Response:
    gestor = _gestor(request)
    herramienta = obtener_herramienta(request.query_params.get("herramienta", ""))
    if herramienta is None:
        return _error(404, "herramienta-no-encontrada")
    tipo = request.headers.get("content-type", "").split(";")[0].strip().lower()
    # Exigir el tipo también obliga a la comprobación previa de CORS desde otra web.
    if tipo != "application/pdf":
        return _error(415, "tipo-no-admitido")
    opciones = _leer_opciones(request.headers.get(CABECERA_OPCIONES))
    if opciones is None:
        return _error(400, "opciones-no-validas")

    # El cuerpo es todo lo que entra en el trabajo: este es el tope total por trabajo.
    limite = min(gestor.config.tamano_maximo_bytes, herramienta.ficha.limites.tamano_maximo_bytes)
    declarado = _tamano_declarado(request)
    if declarado is not None and declarado > limite:
        return _rechazo(herramienta, declarado, 413, "demasiado-grande")

    try:
        id_trabajo, entrada = gestor.reservar(limite, herramienta.ficha.limites.tiempo_maximo_s)
    except (ColaLlena, OSError):
        # Sin hueco en la cola, sin presupuesto, sin tiempo para procesarlo antes de que
        # caduque o sin sitio para crear la carpeta.
        return _rechazo(herramienta, max(declarado or 0, 0), 503, "cola-llena")
    try:
        async with asyncio.timeout(gestor.config.tiempo_subida_s):
            tamano = await guardar_subida(request.stream(), entrada, limite)
    except SubidaDemasiadoGrande:
        gestor.liberar(id_trabajo)
        return _rechazo(herramienta, limite, 413, "demasiado-grande")
    except TimeoutError:
        # Antes que OSError, del que TimeoutError es subclase.
        gestor.liberar(id_trabajo)
        return _rechazo(herramienta, max(declarado or 0, 0), 408, "subida-lenta")
    except ClientDisconnect:
        gestor.liberar(id_trabajo)
        return Response(status_code=400)
    except OSError:
        # Sin sitio en la carpeta de trabajos: el servidor no admite más por ahora.
        gestor.liberar(id_trabajo)
        return _rechazo(herramienta, max(declarado or 0, 0), 503, "cola-llena")
    except BaseException:
        gestor.liberar(id_trabajo)
        raise
    if tamano == 0:
        gestor.liberar(id_trabajo)
        return _error(400, "sin-archivos")

    try:
        trabajo = gestor.encolar(id_trabajo, herramienta, tamano, opciones)
    except ReservaCaducada:
        # La subida ha durado tanto que la limpieza ya se llevó su carpeta.
        gestor.liberar(id_trabajo)
        return _rechazo(herramienta, tamano, 408, "subida-lenta")
    except ColaLlena:
        gestor.liberar(id_trabajo)
        return _rechazo(herramienta, tamano, 503, "cola-llena")
    return JSONResponse(_estado(trabajo) | {"id": trabajo.id}, status_code=202, headers=_SIN_CACHE)


def _estado(trabajo: Trabajo) -> dict[str, object]:
    resultado = trabajo.resultado
    return {
        "estado": trabajo.estado,
        "donde": trabajo.donde,
        "progreso": trabajo.progreso,
        "codigo": trabajo.codigo,
        # Solo con el trabajo terminado: lo que la web debe explicar junto al resultado.
        "aviso": resultado.aviso if trabajo.estado == "terminado" and resultado else None,
    }


def _buscar(request: Request, id_trabajo: str) -> Trabajo | None:
    if not es_id(id_trabajo):
        return None
    trabajo = _gestor(request).obtener(id_trabajo)
    if trabajo is None or trabajo.descargado:
        return None
    return trabajo


@router.get("/{id_trabajo}")
async def consultar_trabajo(request: Request, id_trabajo: str) -> Response:
    trabajo = _buscar(request, id_trabajo)
    if trabajo is None:
        return _error(404, "trabajo-no-encontrado")
    return JSONResponse(_estado(trabajo), headers=_SIN_CACHE)


@router.delete("/{id_trabajo}")
async def cancelar_trabajo(request: Request, id_trabajo: str) -> Response:
    """Para el trabajo si sigue en marcha y borra su carpeta, también con el resultado listo.
    Lo usa el botón de cancelar de la web. Con la descarga empezada ya no lo encuentra: la
    propia descarga lo borra al terminar."""
    trabajo = _buscar(request, id_trabajo)
    if trabajo is None:
        return _error(404, "trabajo-no-encontrado")
    _gestor(request).borrar(trabajo.id)
    return Response(status_code=204, headers=_SIN_CACHE)


class DescargaUnica(FileResponse):
    """El archivo entero, una sola vez, y después se borra el trabajo pase lo que pase.

    - Sin `Range`: un trozo gastaría la única descarga.
    - Sin `http.response.pathsend`: el servidor leería el archivo después de borrarlo.
    - El borrado va en un `finally`: también si el cliente corta la descarga a medias.
    """

    def __init__(
        self, ruta: str | PathLike[str], *, al_terminar: Callable[[], None], **opciones: Any
    ) -> None:
        super().__init__(ruta, **opciones)
        del self.headers["accept-ranges"]
        self._al_terminar = al_terminar

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        cabeceras = [
            (nombre, valor)
            for nombre, valor in scope.get("headers", [])
            if nombre.lower() not in (b"range", b"if-range")
        ]
        extensiones = {
            nombre: valor
            for nombre, valor in scope.get("extensions", {}).items()
            if nombre != "http.response.pathsend"
        }
        try:
            await super().__call__(
                {**scope, "headers": cabeceras, "extensions": extensiones}, receive, send
            )
        finally:
            self._al_terminar()


@router.get("/{id_trabajo}/resultado")
async def descargar_resultado(request: Request, id_trabajo: str) -> Response:
    gestor = _gestor(request)
    trabajo = _buscar(request, id_trabajo)
    if trabajo is None:
        return _error(404, "trabajo-no-encontrado")
    resultado = trabajo.resultado
    if trabajo.estado != "terminado" or resultado is None:
        return _error(409, "trabajo-no-terminado")
    # Una sola descarga: la segunda petición ya no lo encuentra.
    trabajo.descargado = True
    return DescargaUnica(
        resultado.ruta,
        al_terminar=lambda: gestor.borrar(trabajo.id),
        media_type=resultado.tipo_mime,
        # Nombre que fija la herramienta (kebab-case comprobado por el contrato), nunca el
        # del archivo subido.
        filename=resultado.nombre_sugerido,
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", **_SIN_CACHE},
    )
