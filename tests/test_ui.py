"""Tests de la interfaz gráfica, sin llamar al LLM real (se omiten si falta el extra `ui`)."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

from proyecto_agil import arranque  # noqa: E402
from proyecto_agil.agente import Agente  # noqa: E402
from proyecto_agil.config import DIR_DATOS, Settings  # noqa: E402
from proyecto_agil.herramientas import Herramientas  # noqa: E402
from proyecto_agil.models import Politicas  # noqa: E402
from proyecto_agil.politicas import nombre_segmento  # noqa: E402
from proyecto_agil.repositorio import RepositorioClientes  # noqa: E402
from proyecto_agil.ui import formato_whatsapp, texto_literal  # noqa: E402
from tests.llm_falso import LLMFalso, pide, texto  # noqa: E402

RUTA_UI = str(Path(arranque.__file__).with_name("ui.py"))


@pytest.fixture
def agente_falso(monkeypatch: pytest.MonkeyPatch, politicas: Politicas) -> None:
    """La interfaz arma el agente con un LLM guionado: verifica la identidad y agradece."""
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")

    def crear(settings: Settings) -> tuple[Agente, RepositorioClientes]:
        repositorio = RepositorioClientes.desde_json(DIR_DATOS / "clientes.json")
        llm = LLMFalso(
            [
                pide(("verificar_identidad", {"ultimos_4_cedula": "4821"})),
                texto("¡Gracias, *María*!"),
            ]
        )
        return Agente(llm, Herramientas(repositorio, politicas), 5), repositorio

    monkeypatch.setattr(arranque, "crear_agente", crear)


def test_missing_api_key_shows_configuration_error() -> None:
    app = AppTest.from_file(RUTA_UI).run()

    assert "GEMINI_API_KEY" in app.error[0].value


def test_conversation_shows_reply_trace_and_case_state(agente_falso: None) -> None:
    app = AppTest.from_file(RUTA_UI).run()
    assert len(app.dataframe[0].value) == 8  # Los 8 clientes mock.

    app.sidebar.button[0].click().run()  # Inicia la conversación con el primer cliente (María).
    assert "Te saluda Ágil" in app.chat_message[0].markdown[0].value

    app.chat_input[0].set_value("4821").run()

    assert app.chat_message[-1].markdown[-1].value == "¡Gracias, **María**!"
    assert "verificar_identidad" in app.chat_message[-1].expander[0].label
    assert any("✅ verificada" in m.value for m in app.markdown)


def test_whatsapp_format_is_adapted_to_streamlit_markdown() -> None:
    assert formato_whatsapp("Pagas *$38.50* hoy") == r"Pagas **\$38.50** hoy"
    assert formato_whatsapp("ya en **negrita**") == "ya en **negrita**"


def test_client_text_is_shown_literally() -> None:
    # Sin escapar, "4821." se mostraría como el número de una lista y desaparecería del texto.
    assert texto_literal("4821. Pago $38.50") == r"4821\. Pago \$38\.50"


@pytest.mark.parametrize(
    ("cliente_id", "esperado"),
    [
        ("CLI-001", "Temprana"),
        ("CLI-007", "Mora 30"),
        ("CLI-002", "Mora 60"),
        ("CLI-008", "Mora 90"),
        ("CLI-003", "Más de 90 días"),
        ("CLI-005", "Empresarial"),
    ],
)
def test_segment_name_for_display(
    repositorio: RepositorioClientes, politicas: Politicas, cliente_id: str, esperado: str
) -> None:
    assert nombre_segmento(repositorio.obtener(cliente_id), politicas) == esperado
