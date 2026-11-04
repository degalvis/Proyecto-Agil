"""Modelos Pydantic del dominio: clientes, políticas, promesas de pago y escalamientos."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, WithJsonSchema, model_validator

# Motivos que salen de las reglas de `politicas.yaml`. El modelo solo puede usarlos si las reglas
# los indican para el cliente de la sesión.
MotivoPolitica = Literal[
    "mora_excedida",
    "promesas_incumplidas",
    "monto_excedido",
    "cliente_empresarial",
]
# Motivos que el modelo puede usar al llamar a `escalar_a_humano`.
MotivoEscalamientoAgente = (
    MotivoPolitica | Literal["disputa", "cliente_molesto", "solicita_humano", "fuera_de_politica"]
)
# Motivos reservados al código: solo los usan la herramienta de verificación y el loop del agente.
MotivoEscalamientoSistema = Literal["verificacion_fallida", "limite_iteraciones", "error_tecnico"]
MotivoEscalamiento = MotivoEscalamientoAgente | MotivoEscalamientoSistema


class ModeloInmutable(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Clientes ---


class PagoHistorico(ModeloInmutable):
    fecha: date
    monto: Decimal = Field(gt=0, decimal_places=2)
    canal: str


class Cliente(ModeloInmutable):
    id: str
    nombre: str
    telefono: str
    cedula_ultimos4: str = Field(pattern=r"^\d{4}$")
    tipo: Literal["residencial", "empresarial"]
    servicios: list[str]
    saldo_vencido: Decimal = Field(ge=0, decimal_places=2)
    dias_mora: int = Field(ge=0)
    promesas_incumplidas: int = Field(ge=0)
    historial_pagos: list[PagoHistorico]


# --- Políticas ---


class PoliticaPromesaPago(ModeloInmutable):
    max_dias_plazo: int = Field(ge=0)
    max_cuotas: int = Field(ge=1)


class Segmento(ModeloInmutable):
    """Tramo de mora con sus propias condiciones y tono."""

    nombre: str
    dias_mora_max: int = Field(ge=1)
    tono: str
    promesa_pago: PoliticaPromesaPago
    # Si se define, reemplaza la regla general de promesas incumplidas (para ser más estricto).
    max_promesas_incumplidas: int | None = Field(default=None, ge=0)


class PoliticaEscalamiento(ModeloInmutable):
    max_promesas_incumplidas: int = Field(ge=0)
    monto_maximo_para_agente: Decimal = Field(gt=0)
    escalar_empresariales: bool


class PoliticaConversacion(ModeloInmutable):
    max_intentos_verificacion: int = Field(ge=1)
    tono_empresarial: str
    tono_por_defecto: str


class PoliticaPago(ModeloInmutable):
    canales: list[str] = Field(min_length=1)


class Politicas(ModeloInmutable):
    version: str
    segmentos: list[Segmento] = Field(min_length=1)
    escalamiento: PoliticaEscalamiento
    conversacion: PoliticaConversacion
    pago: PoliticaPago

    @model_validator(mode="after")
    def _segmentos_ordenados(self) -> "Politicas":
        limites = [s.dias_mora_max for s in self.segmentos]
        if limites != sorted(set(limites)):
            raise ValueError("los segmentos deben ir ordenados por dias_mora_max, sin repetir")
        nombres = [s.nombre for s in self.segmentos]
        if len(nombres) != len(set(nombres)):
            raise ValueError("los nombres de los segmentos deben ser únicos")
        return self

    @property
    def max_dias_mora_para_agente(self) -> int:
        """Mora máxima que gestiona el agente: el límite del último segmento."""
        return self.segmentos[-1].dias_mora_max

    def segmento_para(self, dias_mora: int) -> Segmento | None:
        """Segmento que corresponde a esa mora, o None si supera a todos (va a un humano)."""
        return next((s for s in self.segmentos if dias_mora <= s.dias_mora_max), None)


# --- Resultados de la gestión ---


class Cuota(ModeloInmutable):
    # El modelo de lenguaje envía números; internamente se validan y guardan como Decimal.
    # Se normaliza a 2 decimales para que 72.5 se muestre y guarde como 72.50.
    monto: Annotated[
        Decimal,
        AfterValidator(lambda monto: monto.quantize(Decimal("0.01"))),
        WithJsonSchema({"type": "number", "description": "Monto de la cuota en USD."}),
    ] = Field(gt=0, decimal_places=2)
    fecha: date = Field(description="Fecha de pago comprometida (AAAA-MM-DD).")


class PromesaPago(ModeloInmutable):
    cliente_id: str
    cuotas: list[Cuota]
    registrada_el: date


class Escalamiento(ModeloInmutable):
    numero_caso: str
    cliente_id: str
    motivo: MotivoEscalamiento
    resumen: str
