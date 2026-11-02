"""Punto de entrada: `uv run proyecto-agil` o `python -m proyecto_agil`."""

import sys

from proyecto_agil.cli import main

if __name__ == "__main__":
    sys.exit(main())
