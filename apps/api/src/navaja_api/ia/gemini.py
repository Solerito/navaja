"""Gemini: API de Google (`generativelanguage.googleapis.com`), `generateContent`.

La clave va en la cabecera `x-goog-api-key`, nunca en la URL. El modelo es provisional hasta
la prueba con clave real (tarea 15, aparcada): no está elegido. Se cambia con
NAVAJA_GEMINI_MODELO.
"""

import base64
import threading

from navaja_api.config import (
    GEMINI_MODELO_POR_DEFECTO,
    GEMINI_URL_POR_DEFECTO,
    IA_TIEMPO_PAGINA_S_POR_DEFECTO,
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

TOKENS_MAXIMOS = 8192
# `MAX_TOKENS`: la respuesta está cortada, pero lo que trae sirve.
_FINES_VALIDOS = frozenset({"STOP", "MAX_TOKENS"})


class ProveedorGemini(ProveedorHttp):
    nombre: NombreProveedor = "gemini"

    def __init__(
        self,
        clave: Secreto,
        *,
        url_base: str = GEMINI_URL_POR_DEFECTO,
        modelo: str = GEMINI_MODELO_POR_DEFECTO,
        tiempo_pagina_s: float = IA_TIEMPO_PAGINA_S_POR_DEFECTO,
    ) -> None:
        super().__init__(clave, url_base=url_base, modelo=modelo, tiempo_pagina_s=tiempo_pagina_s)

    def convertir_pagina(
        self, pagina: Pagina, *, limite: float, cancelar: threading.Event | None = None
    ) -> Respuesta:
        imagen = base64.b64encode(pagina.imagen_png).decode("ascii")
        cuerpo = {
            "systemInstruction": {"parts": [{"text": INSTRUCCIONES}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": pedido_de_usuario(pagina)},
                        {"inlineData": {"mimeType": "image/png", "data": imagen}},
                    ],
                }
            ],
            "generationConfig": {"temperature": 0, "maxOutputTokens": TOKENS_MAXIMOS},
        }
        datos = enviar_json(
            # `ConfigIA` exige un modelo sin barras: no puede cambiar la ruta.
            f"{self.url_base}/models/{self.modelo}:generateContent",
            cuerpo,
            {"x-goog-api-key": self._clave.revelar()},
            limite=self._limite(limite),
            cancelar=cancelar,
        )
        texto, cortada = texto_de_respuesta(datos)
        return Respuesta(texto, "gemini", cortada)


def texto_de_respuesta(datos: object) -> tuple[str, bool]:
    """El texto de `candidates[0].content.parts` (sin las partes de razonamiento, `thought`) y
    si está cortado (`MAX_TOKENS`).

    Sin candidatos (petición bloqueada) o con otro `finishReason` (`SAFETY`, `RECITATION`...):
    `ia-respuesta-no-valida`. `MAX_TOKENS` vale si trae algo.
    """
    texto: str | None = None
    cortada = False
    if isinstance(datos, dict):
        candidatos = datos.get("candidates")
        if isinstance(candidatos, list) and candidatos and isinstance(candidatos[0], dict):
            candidato = candidatos[0]
            fin = candidato.get("finishReason")
            contenido = candidato.get("content")
            partes = contenido.get("parts", []) if isinstance(contenido, dict) else []
            if isinstance(partes, list):
                textos = [
                    parte["text"]
                    for parte in partes
                    if isinstance(parte, dict)
                    and isinstance(parte.get("text"), str)
                    and not parte.get("thought")
                ]
                unido = "".join(textos)
                if fin == "STOP" or (fin in _FINES_VALIDOS and unido.strip()):
                    texto = unido
                    cortada = fin == "MAX_TOKENS"
    if texto is None:
        raise ErrorIA("ia-respuesta-no-valida", 200)
    return texto, cortada
