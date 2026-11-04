from decimal import Decimal
from pathlib import Path

import pytest

from proyecto_agil.config import DIR_DATOS, ConfigError
from proyecto_agil.models import Politicas
from proyecto_agil.politicas import cargar_politicas, evaluar_escalamiento, tono_para
from proyecto_agil.repositorio import RepositorioClientes


def test_loads_policies_from_yaml(politicas: Politicas) -> None:
    assert [s.nombre for s in politicas.segmentos] == ["temprana", "mora_30", "mora_60", "mora_90"]
    assert politicas.max_dias_mora_para_agente == 90
    assert politicas.escalamiento.monto_maximo_para_agente == Decimal("500")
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
        ("CLI-005", ["monto_excedido", "cliente_empresarial"]),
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
