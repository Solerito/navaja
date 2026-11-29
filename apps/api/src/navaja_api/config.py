"""Límites y carpeta de los trabajos, leídos de variables de entorno.

Los valores por defecto son los de `docs/arquitectura.md`. Un valor mal escrito
para el arranque: es mejor no levantar el servidor que levantarlo con otro límite.
"""

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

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


def _entero(entorno: Mapping[str, str], nombre: str, por_defecto: int) -> int:
    texto = entorno.get(nombre, "").strip()
    if not texto:
        return por_defecto
    try:
        return int(texto)
    except ValueError:
        # Sin el valor en el mensaje: solo el nombre de la variable.
        raise ValueError(f"{nombre} debe ser un número entero.") from None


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
        permitir_sin_landlock=_interruptor(entorno, "NAVAJA_PERMITIR_SIN_LANDLOCK"),
    )
