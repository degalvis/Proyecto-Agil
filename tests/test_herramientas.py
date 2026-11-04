from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from proyecto_agil.herramientas import EstadoCaso, Herramientas
from proyecto_agil.models import Politicas
from proyecto_agil.repositorio import RepositorioClientes

HOY = date(2026, 11, 2)
CEDULAS = {
    "CLI-001": "4821",
    "CLI-002": "1937",
    "CLI-003": "5562",
    "CLI-005": "3304",
    "CLI-007": "8452",
    "CLI-008": "6093",
}


@pytest.fixture
def herramientas(repositorio: RepositorioClientes, politicas: Politicas) -> Herramientas:
    return Herramientas(repositorio, politicas)


def caso_verificado(herramientas: Herramientas, cliente_id: str) -> EstadoCaso:
    caso = EstadoCaso(cliente_id=cliente_id, hoy=HOY)
    resultado = herramientas.ejecutar(
        "verificar_identidad", {"ultimos_4_cedula": CEDULAS[cliente_id]}, caso
    )
    assert resultado["ok"]
    return caso


def promesa(herramientas: Herramientas, caso: EstadoCaso, *cuotas: tuple[Any, str]) -> Any:
    argumentos = {"cuotas": [{"monto": monto, "fecha": fecha} for monto, fecha in cuotas]}
    return herramientas.ejecutar("registrar_promesa_pago", argumentos, caso)


# --- Verificación de identidad ---


def test_balance_requires_verified_identity(herramientas: Herramientas) -> None:
    caso = EstadoCaso(cliente_id="CLI-001", hoy=HOY)

    resultado = herramientas.ejecutar("consultar_saldo", {}, caso)

    assert resultado["ok"] is False
    assert "verifica la identidad" in resultado["motivo"]


def test_wrong_digits_are_rejected_with_remaining_attempts(herramientas: Herramientas) -> None:
    caso = EstadoCaso(cliente_id="CLI-001", hoy=HOY)

    resultado = herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "0000"}, caso)

    assert resultado["ok"] is False
    assert resultado["motivo"] == "Los dígitos no coinciden."
    assert resultado["intentos_restantes"] == 1
    assert "No escales" in resultado["instruccion"]
    assert caso.verificada is False
    assert caso.escalamiento is None


def test_repeated_failed_verification_escalates(
    herramientas: Herramientas, repositorio: RepositorioClientes
) -> None:
    caso = EstadoCaso(cliente_id="CLI-001", hoy=HOY)

    herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "0000"}, caso)
    resultado = herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "1111"}, caso)

    assert resultado["ok"] is False
    assert resultado["numero_caso"] == "ESC-0001"
    assert caso.escalamiento is not None
    assert caso.escalamiento.motivo == "verificacion_fallida"
    assert repositorio.escalamientos == [caso.escalamiento]


def test_verifying_twice_reports_already_verified(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-001")

    resultado = herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "0000"}, caso)

    assert resultado == {"ok": True, "mensaje": "La identidad ya estaba verificada."}
    assert caso.intentos_verificacion == 0


def test_failed_verification_blocks_other_tools(herramientas: Herramientas) -> None:
    caso = EstadoCaso(cliente_id="CLI-001", hoy=HOY)
    herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "0000"}, caso)
    herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "1111"}, caso)

    # Ni siquiera los dígitos correctos sirven ya: el caso pasó a un humano.
    reintento = herramientas.ejecutar("verificar_identidad", {"ultimos_4_cedula": "4821"}, caso)
    saldo = herramientas.ejecutar("consultar_saldo", {}, caso)

    assert reintento["ok"] is False
    assert saldo["ok"] is False
    assert "escalado" in saldo["motivo"]
    assert caso.verificada is False


# --- Consulta de saldo ---


@pytest.mark.parametrize(
    ("cliente_id", "max_cuotas", "fecha_limite"),
    [
        ("CLI-001", 1, "2026-11-09"),  # Temprana (10 días): solo pago total, plazo de 7 días.
        ("CLI-007", 2, "2026-11-17"),  # Mora 30 (25 días): 2 cuotas, plazo de 15 días.
        ("CLI-002", 3, "2026-12-02"),  # Mora 60 (45 días): 3 cuotas, plazo de 30 días.
        ("CLI-008", 2, "2026-11-17"),  # Mora 90 (75 días): condiciones estándar, 15 días.
        ("CLI-005", 3, "2026-12-02"),  # Empresarial (20 días): condiciones propias, 30 días.
    ],
)
def test_allowed_options_depend_on_delinquency_segment(
    herramientas: Herramientas, cliente_id: str, max_cuotas: int, fecha_limite: str
) -> None:
    caso = caso_verificado(herramientas, cliente_id)

    resultado = herramientas.ejecutar("consultar_saldo", {}, caso)

    assert resultado["ok"] is True
    assert resultado["requiere_humano"] is False
    assert resultado["opciones_permitidas"] == {
        "max_cuotas": max_cuotas,
        "fecha_limite_ultimo_pago": fecha_limite,
    }


def test_balance_of_case_out_of_policy_requires_human(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-003")

    resultado = herramientas.ejecutar("consultar_saldo", {}, caso)

    assert resultado["requiere_humano"] is True
    assert resultado["motivos_escalamiento"] == ["mora_excedida"]
    assert "opciones_permitidas" not in resultado


# --- Promesa de pago ---


def test_full_payment_promise_is_registered(
    herramientas: Herramientas, repositorio: RepositorioClientes
) -> None:
    caso = caso_verificado(herramientas, "CLI-001")

    resultado = promesa(herramientas, caso, (38.50, "2026-11-05"))

    assert resultado["ok"] is True
    assert caso.promesa is not None
    assert caso.promesa.cuotas[0].monto == Decimal("38.50")
    assert repositorio.promesas == [caso.promesa]


def test_promise_amounts_are_normalized_to_two_decimals(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-007")

    resultado = promesa(herramientas, caso, (60, "2026-11-08"), (60, "2026-11-17"))

    assert [c["monto"] for c in resultado["cuotas"]] == ["60.00", "60.00"]


def test_two_installment_promise_is_registered(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-007")

    resultado = promesa(herramientas, caso, (60, "2026-11-08"), (60, "2026-11-17"))

    assert resultado["ok"] is True


def test_mora_60_allows_three_installments_within_30_days(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-002")

    resultado = promesa(
        herramientas, caso, (50, "2026-11-10"), (50, "2026-11-20"), (45, "2026-12-02")
    )

    assert resultado["ok"] is True


@pytest.mark.parametrize(
    ("cuotas", "motivo_esperado"),
    [
        ([(19.25, "2026-11-05"), (19.25, "2026-11-08")], "solo se permite el pago total"),
        ([(38.50, "2026-11-10")], "plazo máximo es de 7 días"),
    ],
)
def test_early_segment_only_allows_full_payment_within_7_days(
    herramientas: Herramientas, cuotas: list[tuple[Any, str]], motivo_esperado: str
) -> None:
    caso = caso_verificado(herramientas, "CLI-001")

    resultado = promesa(herramientas, caso, *cuotas)

    assert resultado["ok"] is False
    assert motivo_esperado in resultado["motivo"]


@pytest.mark.parametrize(
    ("cuotas", "motivo_esperado"),
    [
        ([(120, "2026-11-30")], "plazo máximo es de 15 días"),
        ([(40, "2026-11-05"), (40, "2026-11-10"), (40, "2026-11-15")], "máximo 2 cuotas"),
        ([(100, "2026-11-05")], "suma de las cuotas debe ser igual"),
        ([(120, "2026-10-30")], "no pueden estar en el pasado"),
        ([(60, "2026-11-10"), (60, "2026-11-05")], "fechas distintas y en orden"),
    ],
)
def test_promise_outside_policy_is_rejected(
    herramientas: Herramientas,
    repositorio: RepositorioClientes,
    cuotas: list[tuple[Any, str]],
    motivo_esperado: str,
) -> None:
    caso = caso_verificado(herramientas, "CLI-007")  # Mora 30: 2 cuotas, plazo de 15 días.

    resultado = promesa(herramientas, caso, *cuotas)

    assert resultado["ok"] is False
    assert motivo_esperado in resultado["motivo"]
    assert caso.promesa is None
    assert repositorio.promesas == []


def test_out_of_term_rejection_suggests_valid_deadline(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-007")

    resultado = promesa(herramientas, caso, (120, "2026-12-02"))

    assert "2026-11-17" in resultado["alternativa"]


def test_promise_is_rejected_when_case_requires_human(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-003")

    resultado = promesa(herramientas, caso, (210.75, "2026-11-05"))

    assert resultado["ok"] is False
    assert "requiere un asesor humano" in resultado["motivo"]


def test_promise_requires_verified_identity(herramientas: Herramientas) -> None:
    caso = EstadoCaso(cliente_id="CLI-001", hoy=HOY)

    resultado = promesa(herramientas, caso, (38.50, "2026-11-05"))

    assert resultado["ok"] is False


def test_only_one_promise_per_conversation(herramientas: Herramientas) -> None:
    caso = caso_verificado(herramientas, "CLI-001")
    promesa(herramientas, caso, (38.50, "2026-11-05"))

    resultado = promesa(herramientas, caso, (38.50, "2026-11-06"))

    assert resultado["ok"] is False
    # El rechazo informa la promesa vigente para que el modelo no confirme otra fecha.
    assert resultado["promesa_registrada"] == [{"monto": "38.50", "fecha": "2026-11-05"}]


def test_policy_reason_is_rejected_when_rules_do_not_apply(
    herramientas: Herramientas, repositorio: RepositorioClientes
) -> None:
    caso = caso_verificado(herramientas, "CLI-007")  # 25 días de mora: la mora no está excedida.

    resultado = herramientas.ejecutar(
        "escalar_a_humano", {"motivo": "mora_excedida", "resumen": "Pide un mes."}, caso
    )

    assert resultado["ok"] is False
    assert resultado["motivos_de_politica_aplicables"] == []
    assert caso.escalamiento is None
    assert repositorio.escalamientos == []


@pytest.mark.parametrize(
    ("cliente_id", "motivo"),
    [
        ("CLI-003", "mora_excedida"),  # Motivo de política que sí aplica: 95 días de mora.
        ("CLI-007", "fuera_de_politica"),  # Motivo de conversación: siempre se acepta.
    ],
)
def test_valid_escalation_reasons_are_accepted(
    herramientas: Herramientas, cliente_id: str, motivo: str
) -> None:
    caso = caso_verificado(herramientas, cliente_id)

    resultado = herramientas.ejecutar(
        "escalar_a_humano", {"motivo": motivo, "resumen": "Resumen del caso."}, caso
    )

    assert resultado["ok"] is True
    assert caso.escalamiento is not None
    assert caso.escalamiento.motivo == motivo


# --- Escalamiento y robustez ---


def test_escalation_returns_case_number_and_blocks_further_tools(
    herramientas: Herramientas,
) -> None:
    caso = caso_verificado(herramientas, "CLI-001")

    resultado = herramientas.ejecutar(
        "escalar_a_humano", {"motivo": "disputa", "resumen": "Dice que ya pagó."}, caso
    )
    siguiente = herramientas.ejecutar("consultar_saldo", {}, caso)

    assert resultado == {
        "ok": True,
        "numero_caso": "ESC-0001",
        "mensaje": "Un asesor humano contactará al cliente por este mismo chat.",
    }
    assert siguiente["ok"] is False
    assert "ESC-0001" in siguiente["motivo"]


@pytest.mark.parametrize(
    ("nombre", "argumentos"),
    [
        ("borrar_deuda", {}),
        ("verificar_identidad", {"ultimos_4_cedula": "12ab"}),
        ("consultar_saldo", {"cliente_id": "CLI-005"}),  # No se puede pedir otro cliente.
        ("escalar_a_humano", {"motivo": "otro", "resumen": "x"}),
        # Motivo reservado al código: el modelo no puede escalar por verificación fallida.
        ("escalar_a_humano", {"motivo": "verificacion_fallida", "resumen": "x"}),
    ],
)
def test_invalid_calls_return_error_instead_of_raising(
    herramientas: Herramientas, nombre: str, argumentos: dict[str, Any]
) -> None:
    caso = EstadoCaso(cliente_id="CLI-001", hoy=HOY)

    resultado = herramientas.ejecutar(nombre, argumentos, caso)

    assert resultado["ok"] is False
    assert resultado["motivo"]


def test_tool_definitions_never_expose_customer_id(herramientas: Herramientas) -> None:
    definiciones = herramientas.definiciones()

    assert [d.nombre for d in definiciones] == [
        "verificar_identidad",
        "consultar_saldo",
        "registrar_promesa_pago",
        "escalar_a_humano",
    ]
    assert all(d.descripcion for d in definiciones)
    assert all("cliente_id" not in str(d.parametros) for d in definiciones)
