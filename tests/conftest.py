"""Fixtures compartidos. Cada test corre aislado del entorno real y del `.env` del desarrollador."""

from pathlib import Path

import pytest

from proyecto_agil.config import Settings


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Borra las variables de configuración del entorno y corre desde un directorio sin `.env`."""
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path
