"""Arma el agente con sus datos y políticas. Lo usan el CLI y la interfaz gráfica por igual."""

from proyecto_agil.agente import Agente
from proyecto_agil.config import DIR_DATOS, Settings
from proyecto_agil.herramientas import Herramientas
from proyecto_agil.llm import crear_proveedor
from proyecto_agil.politicas import cargar_politicas
from proyecto_agil.repositorio import RepositorioClientes


def crear_agente(settings: Settings) -> tuple[Agente, RepositorioClientes]:
    """Carga clientes y políticas y devuelve el agente listo para conversar.

    Lanza `ConfigError` con un mensaje claro si los datos o las políticas son inválidos.
    """
    repositorio = RepositorioClientes.desde_json(DIR_DATOS / "clientes.json")
    politicas = cargar_politicas(DIR_DATOS / "politicas.yaml")
    herramientas = Herramientas(repositorio, politicas)
    agente = Agente(crear_proveedor(settings), herramientas, settings.max_iteraciones)
    return agente, repositorio
