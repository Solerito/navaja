"""Petición JSON a un proveedor con la biblioteca estándar (`http.client`).

- TLS verificado (cadena y nombre) y como mínimo TLS 1.2; http:// solo llega aquí para
  127.0.0.1, porque `ConfigIA` no admite otra cosa.
- Sin redirecciones (llevarían la clave a otro sitio) y sin proxies del entorno.
- Tiempo máximo: un vigilante (un hilo por petición) corta el socket cuando vence el plazo
  (`limite`, en `time.monotonic()`) o se activa `cancelar`, esté la petición en el punto que
  esté: la conexión, el TLS, el envío del cuerpo, las cabeceras (aunque lleguen a gotas) o la
  lectura de la respuesta. Lo único que no cubre es la resolución del nombre (DNS), que no se
  puede interrumpir: el plazo se comprueba en cuanto vuelve.
- Cancelable en cualquier momento (por el vigilante, con un retraso de 50 ms como mucho): sale
  `Cancelado`, no un error del proveedor.
- Respuesta con tope de bytes y JSON comprobado antes de devolverlo. Una respuesta que se corta
  antes de su `Content-Length` (o de su último trozo) es `ia-no-disponible`: con otro proveedor
  puede salir bien.

Los errores nunca llevan la clave, las cabeceras ni el cuerpo: se guarda solo el código y el
error limpio se lanza fuera del `except`, sin la excepción original encadenada.
"""

import contextlib
import http.client
import json
import socket
import ssl
import sys
import threading
import time
import urllib.parse
from collections.abc import Mapping
from types import TracebackType
from typing import Literal, Self

from navaja_api.ia.errores import Cancelado, CodigoErrorIA, ErrorIA

RESPUESTA_MAXIMA_BYTES = 2 * 1024 * 1024
_TROZO = 64 * 1024
# Cada cuánto mira el vigilante si se ha cancelado. El plazo lo calcula exacto.
_PERIODO_VIGILANTE_S = 0.05

_CONTEXTO_TLS = ssl.create_default_context()
_CONTEXTO_TLS.minimum_version = ssl.TLSVersion.TLSv1_2


class _Demasiado(Exception):
    """La respuesta pasa de `RESPUESTA_MAXIMA_BYTES`."""


class _Cortada(Exception):
    """La conexión se cierra antes de que llegue todo lo que anunciaba la respuesta."""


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


def _cortar(conector: socket.socket) -> None:
    """Cierra el socket aunque otro hilo esté bloqueado leyendo de él: `shutdown` lo despierta."""
    with contextlib.suppress(OSError):
        conector.shutdown(socket.SHUT_RDWR)
    if sys.platform == "win32":
        # En Windows `shutdown` no despierta una lectura bloqueada, y `close` no cierra de verdad
        # mientras `http.client` tenga su `makefile`: se cierra el mismo socket por otro objeto.
        # (Solo importa en el equipo de desarrollo: la API solo arranca en Linux.)
        with contextlib.suppress(OSError, ValueError):
            socket.socket(fileno=conector.fileno()).close()
    with contextlib.suppress(OSError):
        conector.close()


class _Vigilante:
    """Corta el socket al vencer `limite` o al activarse `cancelar`. Se usa como contexto: el
    hilo nace al entrar y se para al salir. `motivo` dice por qué cortó, si cortó."""

    def __init__(self, limite: float, cancelar: threading.Event | None) -> None:
        self._limite = limite
        self._cancelar = cancelar
        self._fin = threading.Event()
        self._cerrojo = threading.Lock()
        self._conector: socket.socket | None = None
        self.motivo: Literal["plazo", "cancelado"] | None = None
        self._hilo = threading.Thread(target=self._vigilar, daemon=True)

    def __enter__(self) -> Self:
        self._hilo.start()
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        traza: TracebackType | None,
    ) -> None:
        self._fin.set()
        self._hilo.join()

    def registrar(self, conector: socket.socket) -> None:
        """El socket que hay que cortar. Si el plazo ya ha vencido, se corta al registrarlo."""
        with self._cerrojo:
            self._conector = conector
            if self.motivo is not None:
                _cortar(conector)

    def _vigilar(self) -> None:
        while not self._fin.is_set():
            if _cancelado(self._cancelar):
                motivo: Literal["plazo", "cancelado"] = "cancelado"
            elif time.monotonic() >= self._limite:
                motivo = "plazo"
            else:
                restante = self._limite - time.monotonic()
                self._fin.wait(max(0.001, min(_PERIODO_VIGILANTE_S, restante)))
                continue
            with self._cerrojo:
                self.motivo = motivo
                if self._conector is not None:
                    _cortar(self._conector)
            return


def _conectar(url: str, limite: float, vigilante: _Vigilante) -> tuple[socket.socket, str, str]:
    """Abre la conexión (con TLS si hace falta) registrando cada socket en el vigilante.
    Devuelve el socket, la ruta y el nombre del servidor."""
    partes = urllib.parse.urlsplit(url)
    ruta = partes.path or "/"
    servidor = partes.hostname or ""
    if partes.scheme not in ("http", "https"):
        raise ValueError
    puerto = partes.port or (443 if partes.scheme == "https" else 80)
    ultimo: OSError | None = None
    conector: socket.socket | None = None
    for familia, tipo, protocolo, _, direccion in socket.getaddrinfo(
        servidor, puerto, type=socket.SOCK_STREAM
    ):
        candidato = socket.socket(familia, tipo, protocolo)
        vigilante.registrar(candidato)
        try:
            candidato.settimeout(_restante(limite))
            candidato.connect(direccion)
        except OSError as error:
            candidato.close()
            ultimo = error
            continue
        conector = candidato
        break
    if conector is None:
        raise ultimo or OSError
    if partes.scheme == "https":
        # Sin el apretón de manos al envolver: así el socket ya está en el vigilante.
        try:
            seguro = _CONTEXTO_TLS.wrap_socket(
                conector, server_hostname=servidor, do_handshake_on_connect=False
            )
            vigilante.registrar(seguro)
            seguro.settimeout(_restante(limite))
            seguro.do_handshake()
        except BaseException:
            _cortar(conector)
            raise
        conector = seguro
    return conector, ruta, servidor


def _plazo_en_socket(conector: socket.socket | None, limite: float) -> None:
    if conector is not None:
        conector.settimeout(_restante(limite))


def _comprobar_entero(datos: bytearray, esperado: int | None) -> None:
    if esperado is not None and len(datos) < esperado:
        raise _Cortada


def _leer(
    conector: socket.socket | None,
    respuesta: http.client.HTTPResponse,
    limite: float,
    cancelar: threading.Event | None,
) -> bytes:
    longitud = respuesta.getheader("Content-Length")
    esperado = int(longitud) if longitud is not None and longitud.strip().isdigit() else None
    if esperado is not None and esperado > RESPUESTA_MAXIMA_BYTES:
        raise _Demasiado
    datos = bytearray()
    while True:
        if _cancelado(cancelar):
            raise Cancelado
        if respuesta.isclosed():
            # Ya ha llegado todo lo que anunciaba, o la conexión se ha cerrado antes.
            _comprobar_entero(datos, esperado)
            return bytes(datos)
        _plazo_en_socket(conector, limite)
        trozo = respuesta.read1(_TROZO)
        if not trozo:
            _comprobar_entero(datos, esperado)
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
    with _Vigilante(limite, cancelar) as vigilante:
        conexion: http.client.HTTPConnection | None = None
        conector: socket.socket | None = None
        respuesta: http.client.HTTPResponse | None = None
        try:
            conector, ruta, servidor = _conectar(url, limite, vigilante)
            # El socket ya está abierto: la conexión de `http.client` no abre otro.
            clase = (
                http.client.HTTPSConnection
                if url.startswith("https")
                else http.client.HTTPConnection
            )
            conexion = clase(servidor, urllib.parse.urlsplit(url).port)
            conexion.sock = conector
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
        except (_Cortada, OSError, http.client.HTTPException, ValueError):
            # OSError incluye socket.timeout, TimeoutError, ssl.SSLError y la conexión rechazada;
            # también lo que pasa cuando el vigilante corta el socket.
            if vigilante.motivo == "cancelado":
                cancelado = True
            else:
                codigo = "ia-no-disponible"
        finally:
            # El vigilante puede haber cerrado ya el socket: cerrar otra vez no es un error.
            if respuesta is not None:
                with contextlib.suppress(OSError):
                    respuesta.close()
            if conexion is not None:
                with contextlib.suppress(OSError):
                    conexion.close()
            if conector is not None:
                _cortar(conector)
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
