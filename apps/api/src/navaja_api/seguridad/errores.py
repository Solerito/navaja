"""Última barrera ante una excepción sin controlar: que no llegue al registro de uvicorn.

El mensaje de una excepción puede llevar la ruta del archivo de un trabajo, y esa ruta lleva el
id del trabajo, que es la llave para descargar el resultado. Un manejador de `Exception` de
FastAPI no basta: `ServerErrorMiddleware` responde con él y después relanza la excepción, y
uvicorn la registra con su traza.
"""

import json
import logging

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Cuelga de `navaja.trabajos` para salir por el mismo manejador (`configurar_bitacora`).
_registro = logging.getLogger("navaja.trabajos.errores")

_CUERPO = json.dumps({"codigo": "desconocido"}, separators=(",", ":")).encode("ascii")


class CapturarErrores:
    """Middleware ASGI, el más externo: captura cualquier excepción de una petición HTTP,
    registra un mensaje fijo, sin la excepción ni la traza, y responde 500
    `{"codigo": "desconocido"}` si aún no se habían enviado las cabeceras. Si ya se habían
    enviado, solo termina: el servidor cierra la respuesta a medias.

    El arranque y el apagado (`lifespan`) pasan sin tocar: ahí un fallo debe parar el servidor.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        iniciada = False

        async def enviar(mensaje: Message) -> None:
            nonlocal iniciada
            if mensaje["type"] == "http.response.start":
                iniciada = True
            await send(mensaje)

        try:
            await self.app(scope, receive, enviar)
        except Exception:
            _registro.error("Error sin controlar en una petición.")
            if iniciada:
                return
            await send(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(_CUERPO)).encode("ascii")),
                        (b"cache-control", b"no-store"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": _CUERPO})
