.DEFAULT_GOAL := help
.PHONY: help install run ui test lint format check

help: ## Muestra los comandos disponibles
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-10s %s\n", $$1, $$2}'

install: ## Instala dependencias y hooks de pre-commit
	uv sync
	uv run pre-commit install

ui: ## Inicia la interfaz gráfica (Streamlit)
	uv run --extra ui proyecto-agil-ui

run: ## Inicia el chat simulado (argumentos extra, p. ej. ARGS="--traza")
	uv run proyecto-agil $(ARGS)

test: ## Ejecuta los tests con cobertura
	uv run --extra ui pytest --cov --cov-report=term-missing

lint: ## Revisa lint y formato
	uv run ruff check .
	uv run ruff format --check .

format: ## Formatea el código y aplica correcciones de lint
	uv run ruff format .
	uv run ruff check --fix .

check: lint test ## Ejecuta lint y tests (lo que se verifica antes de cada commit)
