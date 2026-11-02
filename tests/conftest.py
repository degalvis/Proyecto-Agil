"""Fixtures compartidos. Cada test corre aislado del entorno real y del `.env` del desarrollador."""

from pathlib import Path

import pytest

from proyecto_agil.config import DIR_DATOS, Settings
from proyecto_agil.models import Politicas
from proyecto_agil.politicas import cargar_politicas
from proyecto_agil.repositorio import RepositorioClientes


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Borra las variables de configuración del entorno y corre desde un directorio sin `.env`."""
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def politicas() -> Politicas:
    return cargar_politicas(DIR_DATOS / "politicas.yaml")


@pytest.fixture
def repositorio() -> RepositorioClientes:
    """Repositorio nuevo en cada test, cargado con los clientes mock reales de `data/`."""
    return RepositorioClientes.desde_json(DIR_DATOS / "clientes.json")
