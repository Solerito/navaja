"""Límites y carpeta de los trabajos, y el proveedor de IA del modo Preciso, leídos de
variables de entorno.

Los valores por defecto son los de `docs/arquitectura.md`. Un valor mal escrito
para el arranque: es mejor no levantar el servidor que levantarlo con otro límite.
"""

import math
import os
import re
import tempfile
import urllib.parse
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NoReturn, get_args

MIB = 1024 * 1024

TAMANO_MAXIMO_MB_POR_DEFECTO = 50
CAPACIDAD_COLA_POR_DEFECTO = 10
SIMULTANEOS_POR_DEFECTO = 1
# Cada trabajo es un proceso con su memoria: la arquitectura admite dos como mucho.
SIMULTANEOS_MAXIMOS = 2
TIEMPO_MAXIMO_S_POR_DEFECTO = 120
TIEMPO_SUBIDA_S_POR_DEFECTO = 120
# El tmpfs de los trabajos mide 512 MiB; el margen cubre temporales y resultados a medias.
PRESUPUESTO_MB_POR_DEFECTO = 448
MEMORIA_TRABAJO_MB_POR_DEFECTO = 768
# La interfaz promete que todo se borra como mucho a los 15 minutos. La limpieza pasa cada
# `intervalo_limpieza_s`, así que caducidad más intervalo no puede pasar de ahí.
BORRADO_MAXIMO_S = 15 * 60
INTERVALO_LIMPIEZA_S_POR_DEFECTO = 30
CADUCIDAD_S_POR_DEFECTO = BORRADO_MAXIMO_S - INTERVALO_LIMPIEZA_S_POR_DEFECTO

NombreProveedor = Literal["nvidia", "gemini"]
PROVEEDORES: tuple[NombreProveedor, ...] = get_args(NombreProveedor)

# Provisionales: los modelos se elegirán con una clave real en la tarea 15 (aparcada), así que
# ninguno está elegido. Se cambian sin tocar el código con NAVAJA_NVIDIA_MODELO y
# NAVAJA_GEMINI_MODELO.
NVIDIA_URL_POR_DEFECTO = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODELO_POR_DEFECTO = "meta/llama-3.2-90b-vision-instruct"
GEMINI_URL_POR_DEFECTO = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODELO_POR_DEFECTO = "gemini-2.5-flash"
# Tiempo máximo de cada petición al proveedor (una página).
IA_TIEMPO_PAGINA_S_POR_DEFECTO = 60
# Tiempo máximo de una conversión del modo Preciso, todas las páginas juntas.
IA_TIEMPO_TOTAL_S_POR_DEFECTO = 300

# Las claves solo se leen al arrancar: después se quitan del entorno del servidor para que no
# las hereden los procesos de los trabajos (ver `retirar_claves_del_entorno`).
VARIABLES_CLAVES = ("NAVAJA_NVIDIA_CLAVE", "NAVAJA_GEMINI_CLAVE")

# Caracteres ASCII visibles: una clave con un salto de línea metería otra cabecera HTTP, y
# `http.client` copiaría el valor en el mensaje de su excepción.
_CLAVE = re.compile(r"[\x21-\x7e]{1,512}")
# El de NVIDIA va en el cuerpo y puede llevar una barra (`organizacion/modelo`). El de Gemini
# va en la ruta de la URL: sin barras.
_MODELO_NVIDIA = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}(/[A-Za-z0-9][A-Za-z0-9._-]{0,127})?")
_MODELO_GEMINI = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
# Solo en este equipo se admite http:// (el servidor falso de las pruebas).
_HOSTS_LOCALES = frozenset({"127.0.0.1", "localhost", "::1"})


class Secreto:
    """Una clave de API. No sale en `repr` ni en `str`, y no se puede enviar a otro proceso:
    los trabajos procesan archivos de desconocidos y nunca deben tenerla."""

    __slots__ = ("_valor",)

    def __init__(self, valor: str) -> None:
        if not isinstance(valor, str) or not _CLAVE.fullmatch(valor):
            # Sin el valor en el mensaje.
            raise ValueError("Una clave de API solo puede llevar caracteres ASCII visibles.")
        self._valor = valor

    def revelar(self) -> str:
        """El valor, solo para la cabecera de la petición al proveedor."""
        return self._valor

    def __repr__(self) -> str:
        return "Secreto('***')"

    __str__ = __repr__

    def __reduce__(self) -> NoReturn:
        raise TypeError("Una clave de API no se envía a otro proceso.")


def _validar_url_base(variable: str, url: str) -> None:
    """https:// con servidor y sin usuario, consulta ni fragmento; http:// solo en local."""
    try:
        partes = urllib.parse.urlsplit(url)
        _ = partes.port  # lanza ValueError si el puerto no es un número
    except ValueError:
        raise ValueError(f"{variable} no es una URL válida.") from None
    local = partes.hostname in _HOSTS_LOCALES
    if partes.scheme != "https" and not (partes.scheme == "http" and local):
        raise ValueError(f"{variable} debe empezar por https://.")
    if not partes.hostname or partes.username is not None or partes.password is not None:
        raise ValueError(f"{variable} debe llevar el servidor y ningún usuario.")
    if partes.query or partes.fragment or "?" in url or "#" in url or url.endswith("/"):
        raise ValueError(f"{variable} no puede llevar consulta, fragmento ni barra final.")


@dataclass(frozen=True)
class ConfigIA:
    """Proveedor de IA del modo Preciso. Sin ninguna clave, el modo Preciso no se ofrece."""

    principal: NombreProveedor = "nvidia"
    reserva: NombreProveedor | None = "gemini"
    """Se prueba si el principal no está disponible o no le queda cupo. `None`: sin reserva."""
    nvidia_clave: Secreto | None = None
    nvidia_url: str = NVIDIA_URL_POR_DEFECTO
    nvidia_modelo: str = NVIDIA_MODELO_POR_DEFECTO
    gemini_clave: Secreto | None = None
    gemini_url: str = GEMINI_URL_POR_DEFECTO
    gemini_modelo: str = GEMINI_MODELO_POR_DEFECTO
    tiempo_pagina_s: float = IA_TIEMPO_PAGINA_S_POR_DEFECTO
    """Tiempo máximo de cada petición al proveedor."""
    tiempo_total_s: float = IA_TIEMPO_TOTAL_S_POR_DEFECTO
    """Tiempo máximo de una conversión entera."""

    def __post_init__(self) -> None:
        if self.principal not in PROVEEDORES:
            raise ValueError("NAVAJA_IA_PROVEEDOR debe ser nvidia o gemini.")
        if self.reserva is not None and self.reserva not in PROVEEDORES:
            raise ValueError("NAVAJA_IA_RESERVA debe ser nvidia, gemini o ninguno.")
        if self.reserva == self.principal:
            raise ValueError("La reserva del proveedor de IA debe ser otro proveedor.")
        for clave in (self.nvidia_clave, self.gemini_clave):
            if clave is not None and not isinstance(clave, Secreto):
                raise ValueError("Las claves de API van dentro de un Secreto.")
        _validar_url_base("NAVAJA_NVIDIA_URL", self.nvidia_url)
        _validar_url_base("NAVAJA_GEMINI_URL", self.gemini_url)
        if not _MODELO_NVIDIA.fullmatch(self.nvidia_modelo):
            raise ValueError("NAVAJA_NVIDIA_MODELO no es un nombre de modelo válido.")
        if not _MODELO_GEMINI.fullmatch(self.gemini_modelo):
            raise ValueError("NAVAJA_GEMINI_MODELO no es un nombre de modelo válido.")
        for tiempo in (self.tiempo_pagina_s, self.tiempo_total_s):
            # `nan` no es mayor ni menor que nada: pasaría la comparación y no vencería nunca.
            if not math.isfinite(tiempo) or tiempo <= 0:
                raise ValueError(
                    "Los tiempos máximos del proveedor de IA deben ser números mayores que cero."
                )
        if self.tiempo_pagina_s > self.tiempo_total_s:
            raise ValueError("El tiempo de una página no puede pasar del tiempo total.")

    @property
    def con_clave(self) -> bool:
        """Si el modo Preciso se ofrece: hay clave del principal o de la reserva. La clave de
        un proveedor que no es ni uno ni otro (`reserva` en `None` y solo la clave del otro) no
        se usa nunca, así que no cuenta. `modo_preciso_disponible` es esta misma regla."""
        claves = {"nvidia": self.nvidia_clave, "gemini": self.gemini_clave}
        usados = [self.principal] + ([] if self.reserva is None else [self.reserva])
        return any(claves[nombre] is not None for nombre in usados)


@dataclass(frozen=True)
class Config:
    carpeta_trabajos: Path
    """Carpeta donde vive cada trabajo. En el contenedor, un tmpfs (`/trabajos`)."""
    tamano_maximo_bytes: int = TAMANO_MAXIMO_MB_POR_DEFECTO * MIB
    """Tope del cuerpo de la subida, que es todo lo que entra en un trabajo."""
    capacidad_cola: int = CAPACIDAD_COLA_POR_DEFECTO
    """Trabajos en cola o procesándose a la vez; los terminados no cuentan."""
    simultaneos: int = SIMULTANEOS_POR_DEFECTO
    tiempo_maximo_s: float = TIEMPO_MAXIMO_S_POR_DEFECTO
    tiempo_subida_s: float = TIEMPO_SUBIDA_S_POR_DEFECTO
    """Tiempo máximo para recibir el cuerpo de la subida."""
    presupuesto_bytes: int = PRESUPUESTO_MB_POR_DEFECTO * MIB
    """Bytes que pueden ocupar a la vez todos los trabajos (subidas, entradas y resultados)."""
    memoria_trabajo_bytes: int = MEMORIA_TRABAJO_MB_POR_DEFECTO * MIB
    """Memoria virtual máxima del proceso de cada trabajo (solo Linux)."""
    caducidad_s: float = CADUCIDAD_S_POR_DEFECTO
    """Tiempo desde la subida tras el que se borra el trabajo, esté como esté."""
    intervalo_limpieza_s: float = INTERVALO_LIMPIEZA_S_POR_DEFECTO
    ia: ConfigIA = field(default_factory=ConfigIA)
    """Proveedor de IA del modo Preciso."""
    permitir_sin_landlock: bool = False
    """En Linux, sin Landlock en el kernel o con una ABI menor que 6 la API no arranca, salvo
    que esto sea `True`: los trabajos correrían sin aislarse de los demás o podrían mandar
    señales al servidor. Solo con `NAVAJA_PERMITIR_SIN_LANDLOCK=1`."""

    def __post_init__(self) -> None:
        if not self.carpeta_trabajos.is_absolute():
            raise ValueError("NAVAJA_CARPETA_TRABAJOS debe ser una ruta absoluta.")
        if self.tamano_maximo_bytes <= 0:
            raise ValueError("El tamaño máximo debe ser mayor que cero.")
        if self.capacidad_cola < 1:
            raise ValueError("La cola debe admitir al menos un trabajo.")
        if not 1 <= self.simultaneos <= SIMULTANEOS_MAXIMOS:
            raise ValueError(f"Los trabajos simultáneos van de 1 a {SIMULTANEOS_MAXIMOS}.")
        if self.tiempo_maximo_s <= 0 or self.tiempo_subida_s <= 0:
            raise ValueError("Los tiempos máximos deben ser mayores que cero.")
        if self.presupuesto_bytes < self.tamano_maximo_bytes:
            raise ValueError("El presupuesto de los trabajos debe admitir al menos una subida.")
        if self.memoria_trabajo_bytes <= 0:
            raise ValueError("La memoria de cada trabajo debe ser mayor que cero.")
        if self.caducidad_s <= 0 or self.intervalo_limpieza_s <= 0:
            raise ValueError("La caducidad y el intervalo de limpieza deben ser mayores que cero.")
        if self.caducidad_s + self.intervalo_limpieza_s > BORRADO_MAXIMO_S:
            raise ValueError(
                f"La caducidad más el intervalo de limpieza no puede pasar de {BORRADO_MAXIMO_S} s."
            )
        # Solo si el modo Preciso se ofrece: sin claves, sus tiempos no se usan y no deben
        # impedir una configuración del servidor que es válida.
        if self.ia.con_clave and self.ia.tiempo_total_s > self.caducidad_s:
            raise ValueError("El tiempo total del modo Preciso no puede pasar de la caducidad.")


def _entero(entorno: Mapping[str, str], nombre: str, por_defecto: int) -> int:
    texto = entorno.get(nombre, "").strip()
    if not texto:
        return por_defecto
    try:
        return int(texto)
    except ValueError:
        # Sin el valor en el mensaje: solo el nombre de la variable.
        raise ValueError(f"{nombre} debe ser un número entero.") from None


def _proveedor(
    entorno: Mapping[str, str],
    nombre: str,
    por_defecto: NombreProveedor | None,
    *,
    admite_ninguno: bool = False,
) -> NombreProveedor | None:
    texto = entorno.get(nombre, "").strip().lower()
    if not texto:
        return por_defecto
    if texto == "ninguno" and admite_ninguno:
        return None
    for proveedor in PROVEEDORES:
        if texto == proveedor:
            return proveedor
    raise ValueError(f"{nombre} no es un proveedor de IA conocido.")


def _clave(entorno: Mapping[str, str], nombre: str) -> Secreto | None:
    texto = entorno.get(nombre, "").strip()
    if not texto:
        return None
    try:
        return Secreto(texto)
    except ValueError:
        pass
    # Fuera del except, sin la excepción original encadenada, y sin el valor en el mensaje.
    raise ValueError(f"{nombre} solo puede llevar caracteres ASCII visibles.")


def _texto(entorno: Mapping[str, str], nombre: str, por_defecto: str) -> str:
    return entorno.get(nombre, "").strip() or por_defecto


def leer_config_ia(entorno: Mapping[str, str] | None = None) -> ConfigIA:
    """El proveedor de IA a partir de `entorno` (por defecto, `os.environ`)."""
    entorno = os.environ if entorno is None else entorno
    principal = _proveedor(entorno, "NAVAJA_IA_PROVEEDOR", "nvidia") or "nvidia"
    otro: NombreProveedor = "gemini" if principal == "nvidia" else "nvidia"
    return ConfigIA(
        principal=principal,
        reserva=_proveedor(entorno, "NAVAJA_IA_RESERVA", otro, admite_ninguno=True),
        nvidia_clave=_clave(entorno, "NAVAJA_NVIDIA_CLAVE"),
        nvidia_url=_texto(entorno, "NAVAJA_NVIDIA_URL", NVIDIA_URL_POR_DEFECTO),
        nvidia_modelo=_texto(entorno, "NAVAJA_NVIDIA_MODELO", NVIDIA_MODELO_POR_DEFECTO),
        gemini_clave=_clave(entorno, "NAVAJA_GEMINI_CLAVE"),
        gemini_url=_texto(entorno, "NAVAJA_GEMINI_URL", GEMINI_URL_POR_DEFECTO),
        gemini_modelo=_texto(entorno, "NAVAJA_GEMINI_MODELO", GEMINI_MODELO_POR_DEFECTO),
        tiempo_pagina_s=_entero(
            entorno, "NAVAJA_IA_TIEMPO_PAGINA_S", IA_TIEMPO_PAGINA_S_POR_DEFECTO
        ),
        tiempo_total_s=_entero(entorno, "NAVAJA_IA_TIEMPO_TOTAL_S", IA_TIEMPO_TOTAL_S_POR_DEFECTO),
    )


def retirar_claves_del_entorno(entorno: MutableMapping[str, str] | None = None) -> None:
    """Quita las claves de API del entorno del servidor una vez leídas.

    Los procesos de los trabajos nacen con una copia del entorno del servidor y, aunque luego
    vacían el suyo, lo heredado sigue en su `/proc/<pid>/environ`: un PDF que explotara un
    fallo del motor podría leerlo. La API se marca como no volcable, así que su propio
    `/proc/<pid>/environ` no lo puede leer otro proceso del mismo usuario.
    """
    entorno = os.environ if entorno is None else entorno
    for nombre in VARIABLES_CLAVES:
        entorno.pop(nombre, None)


def _interruptor(entorno: Mapping[str, str], nombre: str) -> bool:
    """`1` es sí; vacío o `0`, no. Cualquier otro valor no arranca: un «true» o un «sí» mal
    entendidos no deben cambiar el aislamiento."""
    texto = entorno.get(nombre, "").strip()
    if texto in ("", "0"):
        return False
    if texto == "1":
        return True
    raise ValueError(f"{nombre} debe ser 0 o 1.")


def leer_config(entorno: Mapping[str, str] | None = None) -> Config:
    """Construye la configuración a partir de `entorno` (por defecto, `os.environ`)."""
    entorno = os.environ if entorno is None else entorno
    carpeta = entorno.get("NAVAJA_CARPETA_TRABAJOS", "").strip()
    return Config(
        # Fuera del contenedor, una carpeta propia dentro del temporal del sistema.
        carpeta_trabajos=Path(carpeta or Path(tempfile.gettempdir()) / "navaja-trabajos"),
        tamano_maximo_bytes=_entero(
            entorno, "NAVAJA_TAMANO_MAXIMO_MB", TAMANO_MAXIMO_MB_POR_DEFECTO
        )
        * MIB,
        capacidad_cola=_entero(entorno, "NAVAJA_CAPACIDAD_COLA", CAPACIDAD_COLA_POR_DEFECTO),
        simultaneos=_entero(entorno, "NAVAJA_TRABAJOS_SIMULTANEOS", SIMULTANEOS_POR_DEFECTO),
        tiempo_maximo_s=_entero(entorno, "NAVAJA_TIEMPO_MAXIMO_S", TIEMPO_MAXIMO_S_POR_DEFECTO),
        tiempo_subida_s=_entero(entorno, "NAVAJA_TIEMPO_SUBIDA_S", TIEMPO_SUBIDA_S_POR_DEFECTO),
        presupuesto_bytes=_entero(
            entorno, "NAVAJA_PRESUPUESTO_TRABAJOS_MB", PRESUPUESTO_MB_POR_DEFECTO
        )
        * MIB,
        memoria_trabajo_bytes=_entero(
            entorno, "NAVAJA_MEMORIA_TRABAJO_MB", MEMORIA_TRABAJO_MB_POR_DEFECTO
        )
        * MIB,
        caducidad_s=_entero(entorno, "NAVAJA_CADUCIDAD_S", CADUCIDAD_S_POR_DEFECTO),
        ia=leer_config_ia(entorno),
        permitir_sin_landlock=_interruptor(entorno, "NAVAJA_PERMITIR_SIN_LANDLOCK"),
    )
