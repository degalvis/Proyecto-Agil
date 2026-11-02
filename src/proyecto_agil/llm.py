"""Capa de abstracción del proveedor de LLM.

El agente solo conoce los tipos neutrales y el protocolo `ProveedorLLM`. Cambiar de proveedor
(por ejemplo a Amazon Bedrock) requiere una clase nueva y cambiar `LLM_PROVIDER`.
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from google import genai
from google.genai import errors, types

from proyecto_agil.config import Settings

logger = logging.getLogger(__name__)

# --- Tipos neutrales (no dependen de ningún proveedor) ---


@dataclass(frozen=True)
class DefinicionHerramienta:
    nombre: str
    descripcion: str
    parametros: dict[str, Any]  # JSON Schema de los argumentos


@dataclass(frozen=True)
class LlamadaHerramienta:
    id: str | None
    nombre: str
    argumentos: dict[str, Any]


@dataclass(frozen=True)
class ResultadoHerramienta:
    id_llamada: str | None
    nombre: str
    resultado: dict[str, Any]


@dataclass(frozen=True)
class MensajeUsuario:
    texto: str


@dataclass(frozen=True)
class MensajeAsistente:
    texto: str | None
    llamadas: list[LlamadaHerramienta] = field(default_factory=list)
    # Respuesta original del proveedor. Gemini exige devolverla sin cambios en el historial
    # (incluye firmas de razonamiento); el agente la trata como opaca.
    nativo: Any = None


@dataclass(frozen=True)
class ResultadosHerramientas:
    """Resultados de todas las herramientas pedidas en un mismo turno del modelo."""

    resultados: list[ResultadoHerramienta]


Mensaje = MensajeUsuario | MensajeAsistente | ResultadosHerramientas


class ErrorLLM(Exception):
    """El proveedor de LLM no respondió correctamente, incluso tras reintentar."""


class ProveedorLLM(Protocol):
    def generar(
        self,
        system_prompt: str,
        historial: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> MensajeAsistente: ...


# --- Gemini ---


class GeminiProvider:
    TIMEOUT_MS = 30_000
    ESPERA_REINTENTO_S = 2.0

    def __init__(self, api_key: str, modelo: str) -> None:
        self._modelo = modelo
        self._cliente = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=self.TIMEOUT_MS)
        )

    def generar(
        self,
        system_prompt: str,
        historial: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> MensajeAsistente:
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=h.nombre,
                            description=h.descripcion,
                            parameters_json_schema=h.parametros,
                        )
                        for h in herramientas
                    ]
                )
            ],
            # El loop del agente es nuestro: el SDK no debe ejecutar funciones por su cuenta.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        contenidos = [self._a_contenido(mensaje) for mensaje in historial]

        respuesta = self._con_reintento(
            lambda: self._cliente.models.generate_content(
                model=self._modelo, contents=contenidos, config=config
            )
        )
        return self._a_mensaje_asistente(respuesta)

    def _con_reintento(
        self, llamada: Callable[[], types.GenerateContentResponse]
    ) -> types.GenerateContentResponse:
        """Reintenta una vez ante fallas transitorias (5xx, 429, red); el resto falla ya."""
        for intento in (1, 2):
            try:
                return llamada()
            except errors.APIError as exc:
                transitorio = isinstance(exc, errors.ServerError) or exc.code == 429
                if not transitorio or intento == 2:
                    raise ErrorLLM(
                        f"Gemini rechazó la solicitud ({exc.code} {exc.status}). "
                        "Revisa GEMINI_API_KEY, LLM_MODEL y los límites de tu cuenta."
                    ) from exc
                logger.warning("Falla transitoria de Gemini (%s); reintentando.", exc.code)
            except Exception as exc:  # Red, timeout: cualquier falla fuera de la API.
                if intento == 2:
                    raise ErrorLLM(f"No se pudo contactar a Gemini: {exc}") from exc
                logger.warning("No se pudo contactar a Gemini (%s); reintentando.", exc)
            time.sleep(self.ESPERA_REINTENTO_S)
        raise AssertionError("inalcanzable")

    @staticmethod
    def _a_contenido(mensaje: Mensaje) -> types.Content:
        match mensaje:
            case MensajeUsuario(texto=texto):
                return types.Content(role="user", parts=[types.Part.from_text(text=texto)])
            case MensajeAsistente(nativo=types.Content() as nativo):
                return nativo
            case MensajeAsistente(texto=texto, llamadas=llamadas):
                partes = [types.Part.from_text(text=texto)] if texto else []
                partes += [
                    types.Part(
                        function_call=types.FunctionCall(
                            id=llamada.id, name=llamada.nombre, args=llamada.argumentos
                        )
                    )
                    for llamada in llamadas
                ]
                return types.Content(role="model", parts=partes)
            case ResultadosHerramientas(resultados=resultados):
                return types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            function_response=types.FunctionResponse(
                                id=r.id_llamada, name=r.nombre, response=r.resultado
                            )
                        )
                        for r in resultados
                    ],
                )

    @staticmethod
    def _a_mensaje_asistente(respuesta: types.GenerateContentResponse) -> MensajeAsistente:
        contenido = respuesta.candidates[0].content if respuesta.candidates else None
        if contenido is None or not contenido.parts:
            return MensajeAsistente(texto=None)

        llamadas = [
            LlamadaHerramienta(id=fc.id, nombre=fc.name or "", argumentos=dict(fc.args or {}))
            for fc in respuesta.function_calls or []
        ]
        # Solo el texto visible: se omiten los "pensamientos" del modelo.
        texto = "".join(p.text for p in contenido.parts if p.text and not p.thought).strip()
        return MensajeAsistente(texto=texto or None, llamadas=llamadas, nativo=contenido)


def crear_proveedor(settings: Settings) -> ProveedorLLM:
    match settings.llm_provider:
        case "gemini":
            return GeminiProvider(settings.gemini_api_key.get_secret_value(), settings.llm_model)
