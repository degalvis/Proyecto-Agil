"""Reglas de negocio: carga `data/politicas.yaml` y evalúa cuándo un caso debe ir a un humano.

Estas reglas se aplican en código, no en el prompt: el LLM no puede saltárselas.
"""

from pathlib import Path

import yaml
from pydantic import ValidationError

from proyecto_agil.config import ConfigError
from proyecto_agil.models import Cliente, MotivoPolitica, PoliticaPromesaPago, Politicas


def cargar_politicas(ruta: Path) -> Politicas:
    """Carga y valida las políticas; falla con un mensaje claro si el archivo es inválido."""
    try:
        datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
        return Politicas.model_validate(datos)
    except FileNotFoundError:
        raise ConfigError(f"No se encontró el archivo de políticas: {ruta}") from None
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"Archivo de políticas inválido ({ruta}):\n{exc}") from None


def evaluar_escalamiento(cliente: Cliente, politicas: Politicas) -> list[MotivoPolitica]:
    """Devuelve los motivos por los que el caso debe gestionarlo un humano (vacío si ninguno)."""
    reglas = politicas.escalamiento
    segmento = politicas.segmento_para(cliente.dias_mora)
    motivos: list[MotivoPolitica] = []
    if segmento is None:
        motivos.append("mora_excedida")
    max_promesas = reglas.max_promesas_incumplidas
    if segmento is not None and segmento.max_promesas_incumplidas is not None:
        max_promesas = segmento.max_promesas_incumplidas
    if cliente.promesas_incumplidas > max_promesas:
        motivos.append("promesas_incumplidas")
    if cliente.saldo_vencido > getattr(reglas.monto_maximo_para_agente, cliente.tipo):
        motivos.append("monto_excedido")
    return motivos


def condiciones_para(cliente: Cliente, politicas: Politicas) -> PoliticaPromesaPago | None:
    """Condiciones de pago que el agente puede ofrecer, o None si la mora supera todo segmento.

    Los empresariales usan sus propias condiciones; los residenciales, las de su segmento.
    """
    segmento = politicas.segmento_para(cliente.dias_mora)
    if segmento is None:
        return None
    if cliente.tipo == "empresarial":
        return politicas.empresarial.promesa_pago
    return segmento.promesa_pago


def tono_para(cliente: Cliente, politicas: Politicas) -> str:
    """Tono que debe usar el agente con este cliente, según su tipo y su segmento de mora."""
    if cliente.tipo == "empresarial":
        return politicas.empresarial.tono
    segmento = politicas.segmento_para(cliente.dias_mora)
    return segmento.tono if segmento else politicas.conversacion.tono_por_defecto


NOMBRES_SEGMENTO = {
    "temprana": "Temprana",
    "mora_30": "Mora 30",
    "mora_60": "Mora 60",
    "mora_90": "Mora 90",
}


def nombre_segmento(cliente: Cliente, politicas: Politicas) -> str:
    """Nombre legible del segmento del cliente, para mostrarlo en el CLI y en la interfaz."""
    segmento = politicas.segmento_para(cliente.dias_mora)
    if segmento is None:
        return f"Más de {politicas.max_dias_mora_para_agente} días"
    if cliente.tipo == "empresarial":
        return "Empresarial"
    return NOMBRES_SEGMENTO.get(segmento.nombre, segmento.nombre)
