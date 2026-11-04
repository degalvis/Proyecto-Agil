import re
from decimal import Decimal
from pathlib import Path

import pytest

from proyecto_agil.config import DIR_DATOS, ConfigError
from proyecto_agil.models import Politicas
from proyecto_agil.politicas import (
    cargar_politicas,
    condiciones_para,
    evaluar_escalamiento,
    tono_para,
)
from proyecto_agil.repositorio import RepositorioClientes


def test_loads_policies_from_yaml(politicas: Politicas) -> None:
    assert [s.nombre for s in politicas.segmentos] == ["temprana", "mora_30", "mora_60", "mora_90"]
    assert politicas.max_dias_mora_para_agente == 90
    assert politicas.escalamiento.monto_maximo_para_agente.residencial == Decimal("500")
    assert politicas.escalamiento.monto_maximo_para_agente.empresarial == Decimal("3000")
    assert politicas.limites_globales.max_dias_plazo == 60
    assert politicas.pago.canales


@pytest.mark.parametrize(
    ("dias_mora", "segmento_esperado"),
    [
        (1, "temprana"),
        (15, "temprana"),
        (16, "mora_30"),
        (30, "mora_30"),
        (31, "mora_60"),
        (60, "mora_60"),
        (61, "mora_90"),
        (90, "mora_90"),
        (91, None),  # Recuperación especializada: humano.
    ],
)
def test_segment_boundaries_have_no_gaps(
    politicas: Politicas, dias_mora: int, segmento_esperado: str | None
) -> None:
    segmento = politicas.segmento_para(dias_mora)

    assert (segmento.nombre if segmento else None) == segmento_esperado


def test_mora_90_escalates_with_a_single_broken_promise(
    repositorio: RepositorioClientes, politicas: Politicas
) -> None:
    mora_90 = repositorio.obtener("CLI-008").model_copy(update={"promesas_incumplidas": 1})
    mora_30 = repositorio.obtener("CLI-007").model_copy(update={"promesas_incumplidas": 1})

    assert evaluar_escalamiento(mora_90, politicas) == ["promesas_incumplidas"]
    assert evaluar_escalamiento(mora_30, politicas) == []  # La regla general tolera 1.


@pytest.mark.parametrize(
    ("cliente_id", "fragmento_tono"),
    [
        ("CLI-001", "recordatorio"),  # Temprana
        ("CLI-002", "Empático"),  # Mora 60
        ("CLI-008", "firme"),  # Mora 90
        ("CLI-005", "Formal"),  # Empresarial, sin importar la mora
        ("CLI-003", "Cordial y respetuoso"),  # Más de 90 días: tono por defecto
    ],
)
def test_tone_depends_on_segment_and_customer_type(
    repositorio: RepositorioClientes, politicas: Politicas, cliente_id: str, fragmento_tono: str
) -> None:
    assert fragmento_tono in tono_para(repositorio.obtener(cliente_id), politicas)


def test_missing_policies_file_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="No se encontró el archivo de políticas"):
        cargar_politicas(tmp_path / "no-existe.yaml")


@pytest.mark.parametrize(
    "contenido",
    [
        "version: [sin cerrar",  # YAML mal formado
        "version: '1'\nescalamiento: {}\n",  # faltan secciones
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
        ("CLI-005", []),  # Empresarial de 1850 USD: dentro de su límite de 3000 USD.
        ("CLI-006", []),  # La disputa la detecta la conversación, no una regla de datos.
        ("CLI-007", []),
        ("CLI-008", []),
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


def test_unordered_segments_raise_clear_error(tmp_path: Path) -> None:
    original = (DIR_DATOS / "politicas.yaml").read_text(encoding="utf-8")
    ruta = tmp_path / "politicas.yaml"
    ruta.write_text(original.replace("dias_mora_max: 30", "dias_mora_max: 70"), encoding="utf-8")

    with pytest.raises(ConfigError, match="ordenados por dias_mora_max"):
        cargar_politicas(ruta)


@pytest.mark.parametrize(
    ("cliente_id", "saldo", "motivos_esperados"),
    [
        ("CLI-001", "500.00", []),  # Residencial: el límite es 500 USD inclusive.
        ("CLI-001", "500.01", ["monto_excedido"]),
        ("CLI-005", "3000.00", []),  # Empresarial: el límite es 3000 USD inclusive.
        ("CLI-005", "3000.01", ["monto_excedido"]),
    ],
)
def test_amount_limit_depends_on_customer_type(
    repositorio: RepositorioClientes,
    politicas: Politicas,
    cliente_id: str,
    saldo: str,
    motivos_esperados: list[str],
) -> None:
    cliente = repositorio.obtener(cliente_id).model_copy(update={"saldo_vencido": Decimal(saldo)})

    assert evaluar_escalamiento(cliente, politicas) == motivos_esperados


def test_business_customer_uses_its_own_conditions(
    repositorio: RepositorioClientes, politicas: Politicas
) -> None:
    empresa = repositorio.obtener("CLI-005")  # 20 días: sería Mora 30 si fuera residencial.

    condiciones = condiciones_para(empresa, politicas)

    assert condiciones is not None
    assert (condiciones.max_cuotas, condiciones.max_dias_plazo) == (3, 30)


def test_business_customer_over_90_days_still_escalates(
    repositorio: RepositorioClientes, politicas: Politicas
) -> None:
    empresa = repositorio.obtener("CLI-005").model_copy(update={"dias_mora": 95})

    assert evaluar_escalamiento(empresa, politicas) == ["mora_excedida"]
    assert condiciones_para(empresa, politicas) is None


@pytest.mark.parametrize(
    ("original", "reemplazo", "error"),
    [
        (
            "      max_dias_plazo: 30\n",
            "      max_dias_plazo: 90\n",
            "supera el límite global (60)",
        ),
        ("      max_cuotas: 3\n", "      max_cuotas: 6\n", "supera el límite global (4)"),
    ],
)
def test_conditions_above_global_limits_raise_clear_error(
    tmp_path: Path, original: str, reemplazo: str, error: str
) -> None:
    contenido = (DIR_DATOS / "politicas.yaml").read_text(encoding="utf-8")
    assert original in contenido
    ruta = tmp_path / "politicas.yaml"
    ruta.write_text(contenido.replace(original, reemplazo, 1), encoding="utf-8")

    with pytest.raises(ConfigError, match=re.escape(error)):
        cargar_politicas(ruta)
