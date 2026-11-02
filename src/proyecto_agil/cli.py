"""Chat simulado de WhatsApp en la terminal."""

import argparse
import sys
from collections.abc import Sequence

from proyecto_agil import __version__
from proyecto_agil.config import ConfigError, load_settings

EXIT_CONFIG_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="proyecto-agil",
        description="Chat simulado de WhatsApp con el agente de cobranza de Proyecto Ágil.",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="help", help="Muestra esta ayuda y termina.")
    parser.add_argument(
        "--traza",
        action="store_true",
        help="Muestra cada paso interno del agente (herramienta, argumentos, resultado).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="Muestra la versión y termina.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)

    try:
        load_settings()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return EXIT_CONFIG_ERROR

    print("El chat simulado aún no está implementado.")
    return 0
