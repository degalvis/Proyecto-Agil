"""Reglas de negocio: carga `data/politicas.yaml` y evalúa cuándo un caso debe ir a un humano.

Estas reglas se aplican en código, no en el prompt: el LLM no puede saltárselas.
"""

from pathlib import Path

import yaml
from pydantic import ValidationError

from proyecto_agil.config import ConfigError
from proyecto_agil.models import Cliente, MotivoEscalamiento, Politicas


def cargar_politicas(ruta: Path) -> Politicas:
    """Carga y valida las políticas; falla con un mensaje claro si el archivo es inválido."""
    try:
        datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
        return Politicas.model_validate(datos)
    except FileNotFoundError:
        raise ConfigError(f"No se encontró el archivo de políticas: {ruta}") from None
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"Archivo de políticas inválido ({ruta}):\n{exc}") from None


def evaluar_escalamiento(cliente: Cliente, politicas: Politicas) -> list[MotivoEscalamiento]:
    """Devuelve los motivos por los que el caso debe gestionarlo un humano (vacío si ninguno)."""
    reglas = politicas.escalamiento
    motivos: list[MotivoEscalamiento] = []
    if cliente.dias_mora > reglas.max_dias_mora_para_agente:
        motivos.append("mora_excedida")
    if cliente.promesas_incumplidas > reglas.max_promesas_incumplidas:
        motivos.append("promesas_incumplidas")
    if cliente.saldo_vencido > reglas.monto_maximo_para_agente:
        motivos.append("monto_excedido")
    if reglas.escalar_empresariales and cliente.tipo == "empresarial":
        motivos.append("cliente_empresarial")
    return motivos
