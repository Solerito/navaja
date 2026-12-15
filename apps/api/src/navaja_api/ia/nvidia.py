"""NVIDIA: API compatible con la de OpenAI (`integrate.api.nvidia.com`), modelo de visión.

El modelo y la URL base son provisionales hasta la prueba con clave real (tarea 15, aparcada):
el modelo no está elegido. Se cambia con NAVAJA_NVIDIA_MODELO.
"""

import base64
import threading

from navaja_api.config import (
    IA_TIEMPO_PAGINA_S_POR_DEFECTO,
    NVIDIA_MODELO_POR_DEFECTO,
    NVIDIA_URL_POR_DEFECTO,
    NombreProveedor,
    Secreto,
)
from navaja_api.ia.errores import ErrorIA
from navaja_api.ia.http import enviar_json
from navaja_api.ia.proveedor import (
    INSTRUCCIONES,
    Pagina,
    ProveedorHttp,
    Respuesta,
    pedido_de_usuario,
)

# Provisional (tarea 15): algunos modelos de NVIDIA no admiten más.
TOKENS_MAXIMOS = 4096


class ProveedorNvidia(ProveedorHttp):
    nombre: NombreProveedor = "nvidia"

    def __init__(
        self,
        clave: Secreto,
        *,
        url_base: str = NVIDIA_URL_POR_DEFECTO,
        modelo: str = NVIDIA_MODELO_POR_DEFECTO,
        tiempo_pagina_s: float = IA_TIEMPO_PAGINA_S_POR_DEFECTO,
    ) -> None:
        super().__init__(clave, url_base=url_base, modelo=modelo, tiempo_pagina_s=tiempo_pagina_s)

    def convertir_pagina(
        self, pagina: Pagina, *, limite: float, cancelar: threading.Event | None = None
    ) -> Respuesta:
        imagen = base64.b64encode(pagina.imagen_png).decode("ascii")
        cuerpo = {
            "model": self.modelo,
            # Las instrucciones van en el mensaje del usuario y no como mensaje de sistema:
            # algunos modelos de visión no admiten las dos cosas a la vez.
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": f"{INSTRUCCIONES}\n\n{pedido_de_usuario(pagina)}"},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{imagen}"},
                        },
                    ],
                }
            ],
            "max_tokens": TOKENS_MAXIMOS,
            "temperature": 0,
            "stream": False,
        }
        datos = enviar_json(
            f"{self.url_base}/chat/completions",
            cuerpo,
            {"Authorization": f"Bearer {self._clave.revelar()}"},
            limite=self._limite(limite),
            cancelar=cancelar,
        )
        texto, cortada = texto_de_respuesta(datos)
        return Respuesta(texto, "nvidia", cortada)


def texto_de_respuesta(datos: object) -> tuple[str, bool]:
    """El texto de `choices[0].message.content` y si está cortado, o `ia-respuesta-no-valida`.

    `finish_reason`: `stop` vale; `length` (cortada) vale si trae algo; el resto (por ejemplo
    `content_filter`) no. Un contenido vacío con `stop` es una página sin texto.
    """
    texto: str | None = None
    cortada = False
    if isinstance(datos, dict):
        elecciones = datos.get("choices")
        if isinstance(elecciones, list) and elecciones and isinstance(elecciones[0], dict):
            eleccion = elecciones[0]
            mensaje = eleccion.get("message")
            fin = eleccion.get("finish_reason")
            contenido = mensaje.get("content") if isinstance(mensaje, dict) else None
            if isinstance(contenido, list):
                # Algunas API devuelven el contenido por partes.
                partes = [
                    parte.get("text")
                    for parte in contenido
                    if isinstance(parte, dict) and parte.get("type") == "text"
                ]
                contenido = "".join(p for p in partes if isinstance(p, str))
            if isinstance(contenido, str) and (
                fin in ("stop", None) or (fin == "length" and contenido.strip())
            ):
                texto = contenido
                cortada = fin == "length"
    if texto is None:
        raise ErrorIA("ia-respuesta-no-valida", 200)
    return texto, cortada
