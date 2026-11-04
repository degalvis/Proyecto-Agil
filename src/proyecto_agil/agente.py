"""Loop del agente: alterna llamadas al LLM y ejecución de herramientas hasta tener una respuesta.

Si el LLM falla o el loop alcanza el límite de iteraciones, el código escala el caso a un humano:
el cliente nunca se queda sin respuesta.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from proyecto_agil.herramientas import EstadoCaso, Herramientas
from proyecto_agil.llm import (
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    MensajeUsuario,
    ProveedorLLM,
    ResultadoHerramienta,
    ResultadosHerramientas,
)
from proyecto_agil.models import Cliente, MotivoEscalamiento, Politicas
from proyecto_agil.politicas import tono_para
from proyecto_agil.prompts import construir_system_prompt

logger = logging.getLogger(__name__)

MENSAJE_ESCALAMIENTO_AUTOMATICO = (
    "Disculpa, en este momento no puedo continuar con la gestión. "
    "Un asesor de Liberty te contactará por este chat. Tu número de caso es {numero_caso}."
)


@dataclass(frozen=True)
class PasoTraza:
    """Un paso interno del agente, para mostrarlo en la demo (modo `--traza`)."""

    tipo: Literal["herramienta", "escalamiento_automatico"]
    nombre: str
    argumentos: dict[str, Any]
    resultado: dict[str, Any]


@dataclass
class Sesion:
    """Conversación con un cliente. La memoria vive aquí, solo mientras dura la sesión."""

    caso: EstadoCaso
    system_prompt: str
    historial: list[Mensaje] = field(default_factory=list)
    traza: list[PasoTraza] = field(default_factory=list)

    @property
    def escalada(self) -> bool:
        return self.caso.escalamiento is not None


class Agente:
    def __init__(self, llm: ProveedorLLM, herramientas: Herramientas, max_iteraciones: int) -> None:
        self._llm = llm
        self._herramientas = herramientas
        self._max_iteraciones = max_iteraciones

    @property
    def politicas(self) -> Politicas:
        return self._herramientas.politicas

    def iniciar_sesion(self, cliente: Cliente, hoy: date | None = None) -> Sesion:
        caso = EstadoCaso(cliente_id=cliente.id, hoy=hoy or date.today())
        tono = tono_para(cliente, self._herramientas.politicas)
        return Sesion(caso=caso, system_prompt=construir_system_prompt(cliente, caso.hoy, tono))

    def responder(self, sesion: Sesion, texto: str) -> str:
        """Procesa un mensaje del cliente y devuelve la respuesta del agente."""
        sesion.historial.append(MensajeUsuario(texto))
        definiciones = self._herramientas.definiciones()

        for iteracion in range(1, self._max_iteraciones + 1):
            try:
                respuesta = self._llm.generar(sesion.system_prompt, sesion.historial, definiciones)
            except ErrorLLM as exc:
                logger.error("Falla del LLM: %s", exc)
                return self._escalar_automaticamente(sesion, "error_tecnico", str(exc))

            sesion.historial.append(respuesta)
            logger.debug("Iteración %d: %d llamadas", iteracion, len(respuesta.llamadas))

            if not respuesta.llamadas:
                if respuesta.texto:
                    return respuesta.texto
                return self._escalar_automaticamente(
                    sesion, "error_tecnico", "El modelo devolvió una respuesta vacía."
                )

            resultados = [self._ejecutar(sesion, llamada) for llamada in respuesta.llamadas]
            sesion.historial.append(ResultadosHerramientas(resultados))

        return self._escalar_automaticamente(
            sesion,
            "limite_iteraciones",
            f"El agente no resolvió el mensaje en {self._max_iteraciones} pasos.",
        )

    def _ejecutar(self, sesion: Sesion, llamada: LlamadaHerramienta) -> ResultadoHerramienta:
        resultado = self._herramientas.ejecutar(llamada.nombre, llamada.argumentos, sesion.caso)
        sesion.traza.append(PasoTraza("herramienta", llamada.nombre, llamada.argumentos, resultado))
        return ResultadoHerramienta(llamada.id, llamada.nombre, resultado)

    def _escalar_automaticamente(
        self, sesion: Sesion, motivo: MotivoEscalamiento, detalle: str
    ) -> str:
        escalamiento = self._herramientas.escalar(sesion.caso, motivo, detalle)
        sesion.traza.append(
            PasoTraza(
                "escalamiento_automatico",
                "escalar_a_humano",
                {"motivo": motivo, "resumen": detalle},
                {"numero_caso": escalamiento.numero_caso},
            )
        )
        return MENSAJE_ESCALAMIENTO_AUTOMATICO.format(numero_caso=escalamiento.numero_caso)
