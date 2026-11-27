"""Petición JSON a un proveedor con la biblioteca estándar (`http.client`).

- TLS verificado (cadena y nombre) y como mínimo TLS 1.2; http:// solo llega aquí para
  127.0.0.1, porque `ConfigIA` no admite otra cosa.
- Sin redirecciones (llevarían la clave a otro sitio) y sin proxies del entorno.
- Tiempo máximo: el plazo (`limite`, en `time.monotonic()`) se vuelve a poner en el socket antes
  de cada lectura, así que una respuesta que llegue a gotas no lo alarga. Lo único que no cubre
  es la resolución del nombre (DNS).
- Respuesta con tope de bytes y JSON comprobado antes de devolverlo.
- Cancelable entre lecturas.

Los errores nunca llevan la clave, las cabeceras ni el cuerpo: se guarda solo el código y el
error limpio se lanza fuera del `except`, sin la excepción original encadenada.
"""

import http.client
import json
import socket
import ssl
import threading
import time
import urllib.parse
from collections.abc import Mapping

from navaja_api.ia.errores import Cancelado, CodigoErrorIA, ErrorIA

RESPUESTA_MAXIMA_BYTES = 2 * 1024 * 1024
_TROZO = 64 * 1024

_CONTEXTO_TLS = ssl.create_default_context()
_CONTEXTO_TLS.minimum_version = ssl.TLSVersion.TLSv1_2


class _Demasiado(Exception):
    """La respuesta pasa de `RESPUESTA_MAXIMA_BYTES`."""


def _codigo_de_estado(estado: int) -> CodigoErrorIA:
    """429 (demasiadas peticiones) y 402 (sin crédito): cupo. Todo lo demás, no disponible:
    también 401 y 403 (clave mal puesta) y las redirecciones, que no se siguen."""
    return "ia-cupo-agotado" if estado in (402, 429) else "ia-no-disponible"


def _restante(limite: float) -> float:
    restante = limite - time.monotonic()
    if restante <= 0:
        raise TimeoutError
    return restante


def _cancelado(cancelar: threading.Event | None) -> bool:
    return cancelar is not None and cancelar.is_set()


def _conexion(url: str, tiempo: float) -> tuple[http.client.HTTPConnection, str]:
    partes = urllib.parse.urlsplit(url)
    ruta = partes.path or "/"
    if partes.scheme == "https":
        conexion: http.client.HTTPConnection = http.client.HTTPSConnection(
            partes.hostname or "", partes.port, timeout=tiempo, context=_CONTEXTO_TLS
        )
    elif partes.scheme == "http":
        conexion = http.client.HTTPConnection(partes.hostname or "", partes.port, timeout=tiempo)
    else:
        raise ValueError
    return conexion, ruta


def _plazo_en_socket(conector: socket.socket | None, limite: float) -> None:
    if conector is not None:
        conector.settimeout(_restante(limite))


def _leer(
    conector: socket.socket | None,
    respuesta: http.client.HTTPResponse,
    limite: float,
    cancelar: threading.Event | None,
) -> bytes:
    longitud = respuesta.getheader("Content-Length")
    if (
        longitud is not None
        and longitud.strip().isdigit()
        and int(longitud) > RESPUESTA_MAXIMA_BYTES
    ):
        raise _Demasiado
    datos = bytearray()
    while True:
        if _cancelado(cancelar):
            raise Cancelado
        if respuesta.isclosed():
            # Ya ha llegado todo lo que anunciaba: el socket puede estar cerrado.
            return bytes(datos)
        _plazo_en_socket(conector, limite)
        trozo = respuesta.read1(_TROZO)
        if not trozo:
            return bytes(datos)
        datos += trozo
        if len(datos) > RESPUESTA_MAXIMA_BYTES:
            raise _Demasiado


def enviar_json(
    url: str,
    cuerpo: Mapping[str, object],
    cabeceras: Mapping[str, str],
    *,
    limite: float,
    cancelar: threading.Event | None = None,
) -> object:
    """POST de `cuerpo` en JSON a `url` y la respuesta ya interpretada como JSON.

    Lanza `ErrorIA` (`ia-no-disponible`, `ia-cupo-agotado` o `ia-respuesta-no-valida`) o
    `Cancelado`. Un plazo vencido es `ia-no-disponible`: quien llama sabe si era el de la
    página o el de toda la conversión.
    """
    if _cancelado(cancelar):
        raise Cancelado
    # ASCII: un carácter suelto que no se pueda codificar no rompe la petición.
    datos = json.dumps(cuerpo, separators=(",", ":")).encode("ascii")
    codigo: CodigoErrorIA | None = None
    estado: int | None = None
    cancelado = False
    contenido = b""
    conexion: http.client.HTTPConnection | None = None
    respuesta: http.client.HTTPResponse | None = None
    try:
        conexion, ruta = _conexion(url, _restante(limite))
        conexion.request(
            "POST",
            ruta,
            body=datos,
            headers={
                **cabeceras,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "navaja",
            },
        )
        # Se guarda el socket: si la respuesta cierra la conexión, `conexion.sock` pasa a
        # `None` tras `getresponse()`, pero la respuesta se sigue leyendo de él.
        conector = conexion.sock
        _plazo_en_socket(conector, limite)
        respuesta = conexion.getresponse()
        estado = respuesta.status
        if 200 <= estado < 300:
            contenido = _leer(conector, respuesta, limite, cancelar)
        else:
            # El cuerpo de un error no se lee: podría repetir la petición, clave incluida.
            codigo = _codigo_de_estado(estado)
    except Cancelado:
        cancelado = True
    except _Demasiado:
        codigo = "ia-respuesta-no-valida"
    except (OSError, http.client.HTTPException, ValueError):
        # OSError incluye socket.timeout, TimeoutError, ssl.SSLError y la conexión rechazada.
        codigo = "ia-no-disponible"
    finally:
        if respuesta is not None:
            respuesta.close()
        if conexion is not None:
            conexion.close()
    if cancelado:
        raise Cancelado
    if codigo is not None:
        raise ErrorIA(codigo, estado)
    return _json(contenido, estado)


def _json(contenido: bytes, estado: int | None) -> object:
    valido = True
    try:
        datos = json.loads(contenido.decode("utf-8"))
    except (ValueError, RecursionError):
        # UnicodeDecodeError es un ValueError. RecursionError: JSON anidado sin fin.
        valido = False
    if not valido:
        raise ErrorIA("ia-respuesta-no-valida", estado)
    return datos
