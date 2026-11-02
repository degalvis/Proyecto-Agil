from decimal import Decimal
from pathlib import Path

import pytest

from proyecto_agil.config import ConfigError
from proyecto_agil.models import Politicas
from proyecto_agil.politicas import cargar_politicas, evaluar_escalamiento
from proyecto_agil.repositorio import RepositorioClientes


def test_loads_policies_from_yaml(politicas: Politicas) -> None:
    assert politicas.promesa_pago.max_dias_plazo == 15
    assert politicas.promesa_pago.max_cuotas == 2
    assert politicas.escalamiento.monto_maximo_para_agente == Decimal("500")
    assert politicas.pago.canales


def test_missing_policies_file_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="No se encontró el archivo de políticas"):
        cargar_politicas(tmp_path / "no-existe.yaml")


@pytest.mark.parametrize(
    "contenido",
    [
        "version: [sin cerrar",  # YAML mal formado
        "version: '1'\npromesa_pago:\n  max_dias_plazo: 15\n",  # faltan secciones
    ],
)
def test_invalid_policies_file_raises_clear_error(tmp_path: Path, contenido: str) -> None:
    ruta = tmp_path / "politicas.yaml"
    ruta.write_text(contenido)

    with pytest.raises(ConfigError, match="Archivo de políticas inválido"):
        cargar_politicas(ruta)


@pytest.mark.parametrize(
    ("cliente_id", "motivos_esperados"),
    [
        ("CLI-001", []),
        ("CLI-002", []),
        ("CLI-003", ["mora_excedida"]),
        ("CLI-004", ["promesas_incumplidas"]),
        ("CLI-005", ["monto_excedido", "cliente_empresarial"]),
        ("CLI-006", []),  # La disputa la detecta la conversación, no una regla de datos.
    ],
)
def test_escalation_rules_per_mock_customer(
    repositorio: RepositorioClientes,
    politicas: Politicas,
    cliente_id: str,
    motivos_esperados: list[str],
) -> None:
    cliente = repositorio.obtener(cliente_id)

    assert evaluar_escalamiento(cliente, politicas) == motivos_esperados


def test_invalid_customers_file_raises_clear_error(tmp_path: Path) -> None:
    ruta = tmp_path / "clientes.json"
    ruta.write_text('[{"id": "CLI-X"}]')

    with pytest.raises(ConfigError, match="Archivo de clientes inválido"):
        RepositorioClientes.desde_json(ruta)
