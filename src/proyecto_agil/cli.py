"""Chat simulado de WhatsApp en la terminal."""

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.json import JSON
from rich.panel import Panel
from rich.prompt import IntPrompt
from rich.table import Table

from proyecto_agil import __version__
from proyecto_agil.agente import Agente, PasoTraza, Sesion
from proyecto_agil.arranque import crear_agente
from proyecto_agil.config import ConfigError, load_settings
from proyecto_agil.models import Cliente, Politicas
from proyecto_agil.politicas import nombre_segmento
from proyecto_agil.prompts import mensaje_inicial

EXIT_CONFIG_ERROR = 2
COMANDO_SALIR = "/salir"
ANCHO_BURBUJA = 70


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
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    try:
        agente, repositorio = crear_agente(load_settings())
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return EXIT_CONFIG_ERROR

    consola = Console()

    try:
        cliente = _elegir_cliente(consola, repositorio.listar(), agente.politicas)
        sesion = agente.iniciar_sesion(cliente)
        _chatear(consola, agente, sesion, cliente, mostrar_traza=args.traza)
    except (KeyboardInterrupt, EOFError):
        consola.print("\n[dim]Demo terminada.[/]")
    return 0


def _elegir_cliente(consola: Console, clientes: list[Cliente], politicas: Politicas) -> Cliente:
    tabla = Table(title="Clientes de la campaña (datos ficticios)")
    columnas = (
        "#",
        "Cliente",
        "Tipo",
        "Saldo vencido",
        "Mora",
        "Segmento",
        "Promesas incump.",
        "Cédula",
    )
    for columna in columnas:
        tabla.add_column(columna)
    for numero, cliente in enumerate(clientes, start=1):
        tabla.add_row(
            str(numero),
            cliente.nombre,
            cliente.tipo,
            f"${cliente.saldo_vencido}",
            f"{cliente.dias_mora} días",
            nombre_segmento(cliente, politicas),
            str(cliente.promesas_incumplidas),
            f"…{cliente.cedula_ultimos4}",
        )
    consola.print(tabla)
    opciones = [str(numero) for numero in range(1, len(clientes) + 1)]
    eleccion = IntPrompt.ask("Elige el cliente a contactar", choices=opciones, console=consola)
    return clientes[eleccion - 1]


def _chatear(
    consola: Console, agente: Agente, sesion: Sesion, cliente: Cliente, *, mostrar_traza: bool
) -> None:
    consola.rule(f"WhatsApp · {cliente.nombre} · {cliente.telefono}")
    consola.print(f"[dim]Escribe como si fueras el cliente. {COMANDO_SALIR} para terminar.[/]\n")
    _burbuja_agente(consola, mensaje_inicial(cliente))

    while not sesion.escalada:
        texto = consola.input("[bold cyan]Tú ›[/] ").strip()
        if not texto:
            continue
        if texto.lower() == COMANDO_SALIR:
            break

        pasos_previos = len(sesion.traza)
        with consola.status("Ágil está escribiendo…"):
            respuesta = agente.responder(sesion, texto)
        if mostrar_traza:
            for paso in sesion.traza[pasos_previos:]:
                _mostrar_paso(consola, paso)
        _burbuja_agente(consola, respuesta)

    _mostrar_resultado(consola, sesion)


def _burbuja_agente(consola: Console, texto: str) -> None:
    consola.print(
        Panel(
            texto,
            title="Ágil · Liberty",
            title_align="left",
            border_style="green",
            width=ANCHO_BURBUJA,
        )
    )


def _mostrar_paso(consola: Console, paso: PasoTraza) -> None:
    icono = "🔧" if paso.tipo == "herramienta" else "⚠️"
    contenido = json.dumps(
        {"argumentos": paso.argumentos, "resultado": paso.resultado},
        ensure_ascii=False,
        default=str,
    )
    consola.print(Panel(JSON(contenido), title=f"{icono} {paso.nombre}", border_style="dim yellow"))


def _mostrar_resultado(consola: Console, sesion: Sesion) -> None:
    caso = sesion.caso
    if caso.escalamiento is not None:
        resumen = (
            f"Escalado a un asesor humano · caso [bold]{caso.escalamiento.numero_caso}[/] · "
            f"motivo: {caso.escalamiento.motivo}"
        )
    elif caso.promesa is not None:
        cuotas = ", ".join(f"${c.monto} el {c.fecha.isoformat()}" for c in caso.promesa.cuotas)
        resumen = f"Promesa de pago registrada: {cuotas}"
    else:
        resumen = "Conversación terminada sin acuerdo ni escalamiento."
    consola.rule("Resultado de la gestión")
    consola.print(resumen)


def main_ui() -> int:
    """Lanza la interfaz gráfica (Streamlit). Requiere el extra `ui`."""
    try:
        from streamlit.web import cli as streamlit_cli
    except ImportError:
        print(
            "La interfaz gráfica necesita el extra 'ui': uv run --extra ui proyecto-agil-ui",
            file=sys.stderr,
        )
        return EXIT_CONFIG_ERROR
    ruta = Path(__file__).with_name("ui.py")
    sys.argv = ["streamlit", "run", str(ruta), "--browser.gatherUsageStats=false", *sys.argv[1:]]
    return streamlit_cli.main()
