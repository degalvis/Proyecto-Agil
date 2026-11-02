from pathlib import Path

import pytest

from proyecto_agil.config import URL_API_KEY_GEMINI, ConfigError, load_settings


def test_loads_values_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "otro-modelo")
    monkeypatch.setenv("MAX_ITERACIONES", "3")

    settings = load_settings()

    assert settings.gemini_api_key.get_secret_value() == "test-key"
    assert settings.llm_model == "otro-modelo"
    assert settings.max_iteraciones == 3


def test_applies_defaults_for_optional_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    settings = load_settings()

    assert settings.llm_provider == "gemini"
    assert settings.llm_model == "gemini-3.8-flash"
    assert settings.max_iteraciones == 5


def test_loads_values_from_dotenv_file(isolated_env: Path) -> None:
    (isolated_env / ".env").write_text("GEMINI_API_KEY=from-dotenv\n")

    settings = load_settings()

    assert settings.gemini_api_key.get_secret_value() == "from-dotenv"


def test_missing_api_key_explains_how_to_get_one() -> None:
    with pytest.raises(ConfigError, match="GEMINI_API_KEY: es obligatoria") as exc_info:
        load_settings()

    assert URL_API_KEY_GEMINI in str(exc_info.value)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("LLM_PROVIDER", "proveedor-inexistente"),
        ("MAX_ITERACIONES", "0"),
    ],
)
def test_invalid_value_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv(variable, value)

    with pytest.raises(ConfigError, match=variable):
        load_settings()


def test_api_key_is_never_exposed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-key")

    settings = load_settings()

    assert "super-secret-key" not in repr(settings)
    assert "super-secret-key" not in str(settings)
