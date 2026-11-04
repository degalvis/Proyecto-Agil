"""Tests del loop del agente con un LLM falso: sin red, sin API key y con resultados repetibles.

`LLMFalso` cumple el protocolo `ProveedorLLM`, igual que `GeminiProvider`, pero en lugar de llamar a
un modelo devuelve respuestas guionadas. Así se prueba el loop (ejecutar herramientas, límite de
iteraciones, escalamiento), no la inteligencia del modelo.
"""

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

import pytest

from proyecto_agil.agente import MENSAJE_ESCALAMIENTO_AUTOMATICO, Agente, Sesion
from proyecto_agil.herramientas import Herramientas
from proyecto_agil.llm import (
    DefinicionHerramienta,
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    MensajeAsistente,
    ResultadosHerramientas,
)
from proyecto_agil.models import Politicas
from proyecto_agil.repositorio import RepositorioClientes

HOY = date(2026, 11, 2)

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


CrearAgente = Callable[..., tuple[Agente, Sesion, LLMFalso]]


@pytest.fixture
def crear_agente(repositorio: RepositorioClientes, politicas: Politicas) -> CrearAgente:
    def _crear(
        guion: list[PasoGuion], cliente_id: str = "CLI-001", max_iteraciones: int = 5
    ) -> tuple[Agente, Sesion, LLMFalso]:
        llm = LLMFalso(guion)
        agente = Agente(llm, Herramientas(repositorio, politicas), max_iteraciones)
        sesion = agente.iniciar_sesion(repositorio.obtener(cliente_id), hoy=HOY)
        return agente, sesion, llm

    return _crear


# --- Flujo normal ---


def test_text_reply_is_returned_without_running_tools(crear_agente: CrearAgente) -> None:
    agente, sesion, llm = crear_agente([texto("¡Hola! ¿Me confirmas tu cédula?")])

    respuesta = agente.responder(sesion, "Hola")

    assert respuesta == "¡Hola! ¿Me confirmas tu cédula?"
    assert sesion.traza == []
    assert len(llm.historiales) == 1


def test_requested_tool_runs_and_its_result_goes_back_to_the_llm(
    crear_agente: CrearAgente,
) -> None:
    agente, sesion, llm = crear_agente(
        [pide(("verificar_identidad", {"ultimos_4_cedula": "4821"})), texto("¡Gracias, María!")]
    )

    respuesta = agente.responder(sesion, "4821")

    assert respuesta == "¡Gracias, María!"
    assert sesion.caso.verificada is True
    # En la segunda llamada el LLM recibe el resultado de la herramienta en el historial.
    ultimo = llm.historiales[1][-1]
    assert isinstance(ultimo, ResultadosHerramientas)
    assert ultimo.resultados[0].resultado == {"ok": True, "mensaje": "Identidad verificada."}
    assert [(p.tipo, p.nombre) for p in sesion.traza] == [("herramienta", "verificar_identidad")]


def test_full_conversation_registers_payment_promise(crear_agente: CrearAgente) -> None:
    agente, sesion, _ = crear_agente(
        [
            pide(("verificar_identidad", {"ultimos_4_cedula": "4821"})),
            pide(("consultar_saldo", {})),
            pide(("registrar_promesa_pago", {"cuotas": [{"monto": 38.50, "fecha": "2026-11-06"}]})),
            texto("Listo, quedó registrado tu pago para el viernes 6 de noviembre."),
        ]
    )

    agente.responder(sesion, "4821, pago el viernes")

    assert [p.nombre for p in sesion.traza] == [
        "verificar_identidad",
        "consultar_saldo",
        "registrar_promesa_pago",
    ]
    assert all(p.resultado["ok"] for p in sesion.traza)
    assert sesion.caso.promesa is not None
    assert sesion.escalada is False


def test_several_tools_in_one_turn_return_together(crear_agente: CrearAgente) -> None:
    agente, sesion, llm = crear_agente(
        [
            pide(("verificar_identidad", {"ultimos_4_cedula": "4821"}), ("consultar_saldo", {})),
            texto("Tu saldo es de 38.50 USD."),
        ]
    )

    agente.responder(sesion, "4821, ¿cuánto debo?")

    ultimo = llm.historiales[1][-1]
    assert isinstance(ultimo, ResultadosHerramientas)
    assert [r.nombre for r in ultimo.resultados] == ["verificar_identidad", "consultar_saldo"]
    assert all(r.resultado["ok"] for r in ultimo.resultados)


# --- Salvaguardas: el cliente nunca se queda sin respuesta ---


def test_iteration_limit_escalates_to_human(
    crear_agente: CrearAgente, repositorio: RepositorioClientes
) -> None:
    # El LLM pide herramientas sin parar (el guion repite su último paso).
    agente, sesion, llm = crear_agente([pide(("consultar_saldo", {}))], max_iteraciones=3)

    respuesta = agente.responder(sesion, "Hola")

    assert len(llm.historiales) == 3
    assert respuesta == MENSAJE_ESCALAMIENTO_AUTOMATICO.format(numero_caso="ESC-0001")
    assert sesion.escalada is True
    assert repositorio.escalamientos[0].motivo == "limite_iteraciones"
    assert sesion.traza[-1].tipo == "escalamiento_automatico"


@pytest.mark.parametrize(
    "guion",
    [
        [ErrorLLM("Gemini no respondió tras reintentar.")],
        [MensajeAsistente(texto=None)],  # respuesta vacía: ni texto ni herramientas
    ],
    ids=["error_llm", "respuesta_vacia"],
)
def test_llm_failure_escalates_with_technical_error(
    crear_agente: CrearAgente, repositorio: RepositorioClientes, guion: list[PasoGuion]
) -> None:
    agente, sesion, _ = crear_agente(guion)

    respuesta = agente.responder(sesion, "Hola")

    assert "ESC-0001" in respuesta
    assert sesion.escalada is True
    assert repositorio.escalamientos[0].motivo == "error_tecnico"


# --- El LLM conversa; el código decide ---


def test_promise_without_verification_is_rejected_even_if_llm_tries(
    crear_agente: CrearAgente,
) -> None:
    agente, sesion, _ = crear_agente(
        [
            pide(("registrar_promesa_pago", {"cuotas": [{"monto": 38.50, "fecha": "2026-11-06"}]})),
            texto("Primero necesito verificar tu identidad."),
        ]
    )

    agente.responder(sesion, "Pago el viernes")

    assert sesion.traza[0].resultado["ok"] is False
    assert sesion.caso.promesa is None


def test_case_out_of_policy_cannot_be_negotiated_even_if_llm_tries(
    crear_agente: CrearAgente,
) -> None:
    # CLI-003 tiene 95 días de mora: la política exige un humano.
    agente, sesion, _ = crear_agente(
        [
            pide(("verificar_identidad", {"ultimos_4_cedula": "5562"})),
            pide(
                ("registrar_promesa_pago", {"cuotas": [{"monto": 210.75, "fecha": "2026-11-06"}]})
            ),
            texto("Un asesor te contactará."),
        ],
        cliente_id="CLI-003",
    )

    agente.responder(sesion, "5562, pago el viernes")

    rechazo = sesion.traza[1].resultado
    assert rechazo["ok"] is False
    assert "requiere un asesor humano" in rechazo["motivo"]
    assert sesion.caso.promesa is None


def test_system_prompt_uses_the_tone_of_the_customer_segment(crear_agente: CrearAgente) -> None:
    _, temprana, _ = crear_agente([texto("Hola")], cliente_id="CLI-001")
    _, mora_90, _ = crear_agente([texto("Hola")], cliente_id="CLI-008")

    assert "recordatorio" in temprana.system_prompt
    assert "firme" in mora_90.system_prompt
    assert "firme" not in temprana.system_prompt
