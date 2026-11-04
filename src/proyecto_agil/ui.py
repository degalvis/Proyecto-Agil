"""Interfaz gráfica de la demo con Streamlit: otra cara del mismo agente que usa el CLI.

No contiene lógica de negocio: muestra lo que devuelven el agente y sus herramientas.
Ejecutar con `uv run --extra ui proyecto-agil-ui`.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

import streamlit as st

from proyecto_agil import arranque
from proyecto_agil.agente import Agente, PasoTraza, Sesion
from proyecto_agil.config import ConfigError, load_settings
from proyecto_agil.models import Cliente, Politicas
from proyecto_agil.politicas import condiciones_para, nombre_segmento
from proyecto_agil.prompts import mensaje_inicial
from proyecto_agil.repositorio import RepositorioClientes

AVATAR = {"agente": "🟢", "cliente": "👤"}


@dataclass
class Turno:
    """Un mensaje visible del chat; los del agente llevan los pasos de traza de ese turno."""

    rol: Literal["agente", "cliente"]
    texto: str
    pasos: list[PasoTraza] = field(default_factory=list)


@dataclass
class Conversacion:
    agente: Agente
    repositorio: RepositorioClientes
    cliente: Cliente
    sesion: Sesion
    turnos: list[Turno]


def formato_whatsapp(texto: str) -> str:
    """Adapta el texto del agente al markdown de Streamlit.

    WhatsApp usa `*negrita*` con un asterisco, y Streamlit interpreta `$` como fórmula LaTeX.
    """
    texto = texto.replace("$", r"\$")
    return re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"**\1**", texto)


def texto_literal(texto: str) -> str:
    """Muestra el mensaje del cliente tal cual lo escribió, sin que se interprete como markdown.

    Por ejemplo, "4821. Lo pago el viernes" no debe convertirse en una lista numerada.
    """
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$>~])", r"\\\1", texto)


def filas_clientes(clientes: list[Cliente], politicas: Politicas) -> list[dict[str, str]]:
    return [
        {
            "Cliente": c.nombre,
            "Tipo": c.tipo,
            "Saldo": f"${c.saldo_vencido}",
            "Mora": f"{c.dias_mora} días",
            "Segmento": nombre_segmento(c, politicas),
            "Promesas incump.": str(c.promesas_incumplidas),
            "Cédula": f"…{c.cedula_ultimos4}",
        }
        for c in clientes
    ]


def filas_segmentos(politicas: Politicas) -> list[dict[str, str]]:
    filas = []
    desde = 1
    for s in politicas.segmentos:
        filas.append(
            {
                "Segmento": s.nombre,
                "Mora": f"{desde}–{s.dias_mora_max} días",
                "Cuotas": str(s.promesa_pago.max_cuotas),
                "Plazo": f"{s.promesa_pago.max_dias_plazo} días",
            }
        )
        desde = s.dias_mora_max + 1
    empresarial = politicas.empresarial.promesa_pago
    filas.append(
        {
            "Segmento": "empresarial",
            "Mora": f"hasta {politicas.max_dias_mora_para_agente} días",
            "Cuotas": str(empresarial.max_cuotas),
            "Plazo": f"{empresarial.max_dias_plazo} días",
        }
    )
    return filas


def _cargar_agente() -> tuple[Agente, RepositorioClientes]:
    """Crea un agente nuevo con su propio repositorio (promesas y escalamientos en memoria)."""
    try:
        return arranque.crear_agente(load_settings())
    except ConfigError as exc:
        st.error(str(exc))
        st.stop()
        raise  # st.stop() no retorna; esto solo satisface al verificador de tipos.


def _iniciar_conversacion(cliente_id: str) -> None:
    agente, repositorio = _cargar_agente()
    cliente = repositorio.obtener(cliente_id)
    st.session_state.conversacion = Conversacion(
        agente=agente,
        repositorio=repositorio,
        cliente=cliente,
        sesion=agente.iniciar_sesion(cliente),
        turnos=[Turno("agente", mensaje_inicial(cliente))],
    )


def _barra_lateral(agente: Agente, repositorio: RepositorioClientes) -> bool:
    """Muestra el selector de cliente y las políticas. Devuelve si la traza está activa."""
    clientes = repositorio.listar()
    with st.sidebar:
        st.header("Demo")
        nombres = {c.id: f"{c.nombre} · {c.id}" for c in clientes}
        cliente_id = st.selectbox("Cliente a contactar", list(nombres), format_func=nombres.get)
        conversacion: Conversacion | None = st.session_state.get("conversacion")
        etiqueta = "Reiniciar conversación" if conversacion else "Iniciar conversación"
        if st.button(etiqueta, type="primary", use_container_width=True):
            _iniciar_conversacion(cliente_id)
            st.rerun()

        mostrar_traza = st.toggle("Mostrar traza del agente", value=True)
        with st.expander("Políticas por segmento"):
            st.dataframe(filas_segmentos(agente.politicas), hide_index=True)
            st.caption(f"Versión de `politicas.yaml`: {agente.politicas.version}")
    return mostrar_traza


def _tabla_clientes(agente: Agente, repositorio: RepositorioClientes, abierta: bool) -> None:
    with st.expander("Clientes de la campaña (datos ficticios de `data/clientes.json`)", abierta):
        st.dataframe(
            filas_clientes(repositorio.listar(), agente.politicas),
            hide_index=True,
            use_container_width=True,
        )


def _mostrar_paso(paso: PasoTraza) -> None:
    icono = "🔧" if paso.tipo == "herramienta" else "⚠️"
    estado = "" if paso.resultado.get("ok", True) else " · rechazado"
    with st.expander(f"{icono} {paso.nombre}{estado}"):
        st.json({"argumentos": paso.argumentos, "resultado": paso.resultado})


def _chat(conversacion: Conversacion, mostrar_traza: bool) -> None:
    cliente, sesion = conversacion.cliente, conversacion.sesion
    st.subheader(f"WhatsApp · {cliente.nombre}")
    st.caption(f"{cliente.telefono} · escribe como si fueras el cliente")

    for turno in conversacion.turnos:
        with st.chat_message(turno.rol, avatar=AVATAR[turno.rol]):
            if mostrar_traza:
                for paso in turno.pasos:
                    _mostrar_paso(paso)
            texto = turno.texto
            st.markdown(formato_whatsapp(texto) if turno.rol == "agente" else texto_literal(texto))

    if sesion.caso.escalamiento is not None:
        e = sesion.caso.escalamiento
        st.warning(f"Escalado a un asesor humano · caso **{e.numero_caso}** · motivo: `{e.motivo}`")
    elif sesion.caso.promesa is not None:
        cuotas = ", ".join(f"\\${c.monto} el {c.fecha}" for c in sesion.caso.promesa.cuotas)
        st.success(f"Promesa de pago registrada: {cuotas}")

    texto = st.chat_input("Mensaje del cliente", disabled=sesion.escalada)
    if texto:
        conversacion.turnos.append(Turno("cliente", texto))
        pasos_previos = len(sesion.traza)
        with st.spinner("Ágil está escribiendo…"):
            respuesta = conversacion.agente.responder(sesion, texto)
        conversacion.turnos.append(Turno("agente", respuesta, sesion.traza[pasos_previos:]))
        st.rerun()


def _estado_del_caso(conversacion: Conversacion) -> None:
    cliente, caso = conversacion.cliente, conversacion.sesion.caso
    politicas = conversacion.agente.politicas
    st.subheader("Estado del caso")
    st.caption("Vista del operador: el cliente no ve este panel.")

    st.markdown(f"**Segmento:** {nombre_segmento(cliente, politicas)}")
    condiciones = condiciones_para(cliente, politicas)
    if condiciones is None:
        st.markdown("**Condiciones:** ninguna, va a un humano")
    elif condiciones.max_cuotas == 1:
        st.markdown(f"**Condiciones:** solo pago total, en {condiciones.max_dias_plazo} días")
    else:
        st.markdown(
            f"**Condiciones:** hasta {condiciones.max_cuotas} cuotas "
            f"en {condiciones.max_dias_plazo} días"
        )

    if caso.verificada:
        st.markdown("**Identidad:** ✅ verificada")
    else:
        st.markdown(f"**Identidad:** pendiente · intentos fallidos: {caso.intentos_verificacion}")

    if caso.promesa is None:
        st.markdown("**Promesa:** —")
    else:
        st.markdown("**Promesa:**")
        for cuota in caso.promesa.cuotas:
            st.markdown(f"- \\${cuota.monto} · {cuota.fecha}")

    if caso.escalamiento is None:
        st.markdown("**Escalamiento:** —")
    else:
        st.markdown(
            f"**Escalamiento:** {caso.escalamiento.numero_caso} · `{caso.escalamiento.motivo}`"
        )


def main() -> None:
    st.set_page_config(page_title="Proyecto Ágil · demo", page_icon="💬", layout="wide")
    st.title("Proyecto Ágil · agente de cobranza")

    if "catalogo" not in st.session_state:
        st.session_state.catalogo = _cargar_agente()
    agente, repositorio = st.session_state.catalogo
    mostrar_traza = _barra_lateral(agente, repositorio)

    conversacion: Conversacion | None = st.session_state.get("conversacion")
    _tabla_clientes(agente, repositorio, abierta=conversacion is None)
    if conversacion is None:
        st.info("Elige un cliente en la barra lateral y pulsa **Iniciar conversación**.")
        return

    col_chat, col_estado = st.columns([3, 1], gap="large")
    with col_chat:
        _chat(conversacion, mostrar_traza)
    with col_estado:
        _estado_del_caso(conversacion)


if __name__ == "__main__":  # Streamlit ejecuta el archivo como __main__.
    main()
