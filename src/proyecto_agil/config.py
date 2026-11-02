"""Configuración de la aplicación, leída de variables de entorno y de un `.env` opcional."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

URL_API_KEY_GEMINI = "https://aistudio.google.com/apikey"

# Datos mock y políticas viven en la raíz del repositorio (no dependen del directorio actual).
DIR_DATOS = Path(__file__).resolve().parents[2] / "data"


class ConfigError(Exception):
    """Se lanza cuando la configuración falta o es inválida."""


class Settings(BaseSettings):
    """Configuración en tiempo de ejecución. Cada campo corresponde a una variable de entorno
    con el mismo nombre en mayúsculas."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["gemini"] = Field(
        default="gemini",
        description="Proveedor de LLM. Agregar uno nuevo requiere solo una clase en llm.py.",
    )
    llm_model: str = Field(
        default="gemini-3.8-flash",
        min_length=1,
        description="Modelo del proveedor; debe soportar function calling.",
    )
    gemini_api_key: SecretStr = Field(description="API key de Gemini. Nunca se imprime.")
    max_iteraciones: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Límite de iteraciones del agente por mensaje; al alcanzarlo se escala.",
    )


def load_settings() -> Settings:
    """Carga la configuración y falla rápido con un mensaje legible si algo falta o es inválido."""
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError(_format_validation_error(exc)) from None


def _format_validation_error(exc: ValidationError) -> str:
    lines = ["Configuración inválida:"]
    for error in exc.errors():
        variable = ".".join(str(part) for part in error["loc"]).upper()
        if error["type"] == "missing":
            detail = "es obligatoria y no está definida"
        else:
            detail = f"valor inválido ({error['msg']})"
        lines.append(f"  - {variable}: {detail}")
    lines.append("Defínelas como variables de entorno o en el archivo .env (ver .env.example).")
    lines.append(f"La API key de Gemini se obtiene gratis en {URL_API_KEY_GEMINI}")
    return "\n".join(lines)
