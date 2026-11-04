"""LLM falso compartido por los tests: cumple `ProveedorLLM` y devuelve respuestas guionadas.

Sirve para probar el agente y la interfaz sin red, sin API key y con resultados repetibles.
"""

from collections.abc import Sequence
from typing import Any

from proyecto_agil.llm import DefinicionHerramienta, LlamadaHerramienta, Mensaje, MensajeAsistente

PasoGuion = MensajeAsistente | Exception


class LLMFalso:
    """Devuelve los pasos del guion en orden. Si se acaba, repite el último."""

    def __init__(self, guion: list[PasoGuion]) -> None:
        self._guion = guion
        self.historiales: list[list[Mensaje]] = []  # copia de lo que recibió en cada llamada

    def generar(
        self,
        system_prompt: str,
        historial: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> MensajeAsistente:
        self.historiales.append(list(historial))
        indice = min(len(self.historiales), len(self._guion)) - 1
        paso = self._guion[indice]
        if isinstance(paso, Exception):
            raise paso
        return paso


def texto(contenido: str) -> MensajeAsistente:
    return MensajeAsistente(texto=contenido)


def pide(*llamadas: tuple[str, dict[str, Any]]) -> MensajeAsistente:
    """Respuesta del LLM que pide una o más herramientas."""
    return MensajeAsistente(
        texto=None,
        llamadas=[
            LlamadaHerramienta(id=str(i), nombre=nombre, argumentos=argumentos)
            for i, (nombre, argumentos) in enumerate(llamadas)
        ],
    )
