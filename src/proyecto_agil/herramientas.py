"""Herramientas que el agente puede invocar.

Principio: el LLM elige qué herramienta usar, pero las reglas de negocio se validan aquí, en código.
- Las herramientas nunca reciben `cliente_id` del modelo: operan sobre el cliente de la sesión,
  así el modelo no puede consultar datos de otra persona.
- Nunca lanzan excepciones al agente: devuelven `{"ok": False, "motivo": ...}` para que el modelo
  pueda adaptarse.
- El docstring de cada herramienta es la descripción que lee el modelo.
"""

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from proyecto_agil.llm import DefinicionHerramienta
from proyecto_agil.models import (
    Cliente,
    Cuota,
    Escalamiento,
    MotivoEscalamiento,
    MotivoEscalamientoAgente,
    MotivoPolitica,
    PoliticaPromesaPago,
    Politicas,
    PromesaPago,
)
from proyecto_agil.politicas import evaluar_escalamiento
from proyecto_agil.repositorio import RepositorioClientes

Resultado = dict[str, Any]


@dataclass
class EstadoCaso:
    """Estado de negocio de una conversación con un cliente."""

    cliente_id: str
    hoy: date = field(default_factory=date.today)
    verificada: bool = False
    intentos_verificacion: int = 0
    promesa: PromesaPago | None = None
    escalamiento: Escalamiento | None = None


# --- Entradas de cada herramienta (su JSON Schema es lo que ve el modelo) ---


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntradaVerificarIdentidad(Entrada):
    ultimos_4_cedula: str = Field(
        pattern=r"^\d{4}$", description="Últimos 4 dígitos de la cédula que escribió el cliente."
    )


class EntradaConsultarSaldo(Entrada):
    pass


class EntradaRegistrarPromesaPago(Entrada):
    cuotas: list[Cuota] = Field(
        min_length=1,
        description="Pagos acordados en orden de fecha. Una sola cuota significa pago total.",
    )


class EntradaEscalarAHumano(Entrada):
    motivo: MotivoEscalamientoAgente
    resumen: str = Field(
        min_length=1, max_length=500, description="Resumen breve del caso para el asesor humano."
    )


# --- Herramientas ---


class Herramientas:
    def __init__(self, repositorio: RepositorioClientes, politicas: Politicas) -> None:
        self._repositorio = repositorio
        self._politicas = politicas
        self._registro: dict[str, tuple[Callable[[EstadoCaso, Any], Resultado], type[Entrada]]] = {
            "verificar_identidad": (self.verificar_identidad, EntradaVerificarIdentidad),
            "consultar_saldo": (self.consultar_saldo, EntradaConsultarSaldo),
            "registrar_promesa_pago": (self.registrar_promesa_pago, EntradaRegistrarPromesaPago),
            "escalar_a_humano": (self.escalar_a_humano, EntradaEscalarAHumano),
        }

    @property
    def politicas(self) -> Politicas:
        return self._politicas

    def definiciones(self) -> list[DefinicionHerramienta]:
        return [
            DefinicionHerramienta(
                nombre=nombre,
                descripcion=inspect.getdoc(funcion) or "",
                parametros=modelo.model_json_schema(),
            )
            for nombre, (funcion, modelo) in self._registro.items()
        ]

    def ejecutar(self, nombre: str, argumentos: dict[str, Any], caso: EstadoCaso) -> Resultado:
        """Valida los argumentos y ejecuta la herramienta. Nunca lanza excepciones."""
        if nombre not in self._registro:
            return _rechazo(f"La herramienta '{nombre}' no existe.")
        if caso.escalamiento is not None:
            return _rechazo(
                f"El caso ya fue escalado a un asesor humano ({caso.escalamiento.numero_caso})."
            )
        funcion, modelo = self._registro[nombre]
        try:
            entrada = modelo.model_validate(argumentos)
        except ValidationError as exc:
            errores = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'argumentos'}: {e['msg']}" for e in exc.errors()
            )
            return _rechazo(f"Argumentos inválidos: {errores}")
        return funcion(caso, entrada)

    def escalar(self, caso: EstadoCaso, motivo: MotivoEscalamiento, resumen: str) -> Escalamiento:
        """Registra el escalamiento. También lo usa el agente cuando falla o se queda sin pasos."""
        if caso.escalamiento is None:
            caso.escalamiento = self._repositorio.registrar_escalamiento(
                caso.cliente_id, motivo, resumen
            )
        return caso.escalamiento

    def verificar_identidad(
        self, caso: EstadoCaso, entrada: EntradaVerificarIdentidad
    ) -> Resultado:
        """Verifica la identidad del cliente con los últimos 4 dígitos de su cédula.

        Úsala antes de compartir cualquier dato de la cuenta. Tras varios intentos fallidos el caso
        se escala automáticamente a un asesor humano.
        """
        if caso.verificada:
            return {"ok": True, "mensaje": "La identidad ya estaba verificada."}

        cliente = self._cliente(caso)
        if entrada.ultimos_4_cedula == cliente.cedula_ultimos4:
            caso.verificada = True
            return {"ok": True, "mensaje": "Identidad verificada."}

        caso.intentos_verificacion += 1
        restantes = (
            self._politicas.conversacion.max_intentos_verificacion - caso.intentos_verificacion
        )
        if restantes > 0:
            return _rechazo(
                "Los dígitos no coinciden.",
                intentos_restantes=restantes,
                instruccion=(
                    "Pide amablemente al cliente que revise y escriba los dígitos de nuevo. "
                    "No escales: esta herramienta escala sola si se agotan los intentos."
                ),
            )

        escalamiento = self.escalar(
            caso, "verificacion_fallida", "No se pudo verificar la identidad del cliente."
        )
        return _rechazo(
            "No se pudo verificar la identidad. El caso fue escalado a un asesor humano.",
            numero_caso=escalamiento.numero_caso,
        )

    def consultar_saldo(self, caso: EstadoCaso, entrada: EntradaConsultarSaldo) -> Resultado:
        """Consulta el saldo vencido, los días de mora, los servicios y los pagos recientes.

        Indica además si el caso requiere un asesor humano (`requiere_humano`) y, si no, qué
        opciones de pago están permitidas según el segmento de mora del cliente. Requiere
        identidad verificada.
        """
        if not caso.verificada:
            return _rechazo("Primero verifica la identidad del cliente con verificar_identidad.")

        cliente = self._cliente(caso)
        motivos = evaluar_escalamiento(cliente, self._politicas)
        resultado: Resultado = {
            "ok": True,
            "nombre": cliente.nombre,
            "tipo": cliente.tipo,
            "servicios": cliente.servicios,
            "saldo_vencido_usd": str(cliente.saldo_vencido),
            "dias_mora": cliente.dias_mora,
            "pagos_recientes": [p.model_dump(mode="json") for p in cliente.historial_pagos[:3]],
            "requiere_humano": bool(motivos),
        }
        if motivos:
            resultado["motivos_escalamiento"] = motivos
            resultado["instruccion"] = (
                "No negocies este caso. Explícale al cliente que un asesor lo atenderá y usa "
                "escalar_a_humano con el primer motivo indicado."
            )
        else:
            condiciones = self._condiciones(cliente)
            resultado["opciones_permitidas"] = {
                "max_cuotas": condiciones.max_cuotas,
                "fecha_limite_ultimo_pago": self._fecha_limite(caso, condiciones).isoformat(),
            }
            resultado["canales_pago"] = self._politicas.pago.canales
        return resultado

    def registrar_promesa_pago(
        self, caso: EstadoCaso, entrada: EntradaRegistrarPromesaPago
    ) -> Resultado:
        """Registra el compromiso de pago del cliente: pago total (1 cuota) o en cuotas.

        La suma de las cuotas debe ser igual al saldo vencido, y el número de cuotas y las fechas
        deben respetar las opciones permitidas que indicó consultar_saldo. Si la propuesta no
        cumple, se rechaza explicando el motivo y la alternativa. Requiere identidad verificada.
        """
        if not caso.verificada:
            return _rechazo("Primero verifica la identidad del cliente con verificar_identidad.")
        if caso.promesa is not None:
            return _rechazo(
                "Ya hay una promesa de pago registrada en esta conversación; no se puede cambiar.",
                promesa_registrada=[c.model_dump(mode="json") for c in caso.promesa.cuotas],
                instruccion="Si mencionas la promesa, usa exactamente estas fechas y montos.",
            )

        cliente = self._cliente(caso)
        if evaluar_escalamiento(cliente, self._politicas):
            return _rechazo(
                "Este caso requiere un asesor humano; no se pueden registrar acuerdos.",
                instruccion="Usa escalar_a_humano.",
            )

        error = self._validar_cuotas(caso, cliente, entrada.cuotas)
        if error is not None:
            return error

        cuotas = entrada.cuotas
        caso.promesa = PromesaPago(cliente_id=cliente.id, cuotas=cuotas, registrada_el=caso.hoy)
        self._repositorio.registrar_promesa(caso.promesa)
        return {
            "ok": True,
            "mensaje": "Promesa de pago registrada.",
            "cuotas": [c.model_dump(mode="json") for c in cuotas],
            "canales_pago": self._politicas.pago.canales,
        }

    def escalar_a_humano(self, caso: EstadoCaso, entrada: EntradaEscalarAHumano) -> Resultado:
        """Transfiere el caso a un asesor humano y devuelve el número de caso.

        Úsala si el cliente disputa el cobro, está molesto o en situación vulnerable, pide hablar
        con una persona, insiste en condiciones fuera de política después de ofrecerle las
        permitidas (`fuera_de_politica`), o si consultar_saldo indica `requiere_humano` (en ese
        caso, usa el motivo que indicó).
        """
        if entrada.motivo in get_args(MotivoPolitica):
            aplicables = evaluar_escalamiento(self._cliente(caso), self._politicas)
            if entrada.motivo not in aplicables:
                return _rechazo(
                    f"El motivo '{entrada.motivo}' no aplica a este cliente según las políticas.",
                    motivos_de_politica_aplicables=aplicables,
                    instruccion="Usa el motivo que describa lo que pasó en la conversación.",
                )
        escalamiento = self.escalar(caso, entrada.motivo, entrada.resumen)
        return {
            "ok": True,
            "numero_caso": escalamiento.numero_caso,
            "mensaje": "Un asesor humano contactará al cliente por este mismo chat.",
        }

    # --- Auxiliares ---

    def _cliente(self, caso: EstadoCaso) -> Cliente:
        return self._repositorio.obtener(caso.cliente_id)

    def _condiciones(self, cliente: Cliente) -> PoliticaPromesaPago:
        """Condiciones de pago del segmento del cliente. Solo se usa en casos que no escalan."""
        segmento = self._politicas.segmento_para(cliente.dias_mora)
        assert segmento is not None, "un caso sin segmento siempre escala"
        return segmento.promesa_pago

    @staticmethod
    def _fecha_limite(caso: EstadoCaso, condiciones: PoliticaPromesaPago) -> date:
        return caso.hoy + timedelta(days=condiciones.max_dias_plazo)

    def _validar_cuotas(
        self, caso: EstadoCaso, cliente: Cliente, cuotas: list[Cuota]
    ) -> Resultado | None:
        condiciones = self._condiciones(cliente)
        max_cuotas = condiciones.max_cuotas
        fecha_limite = self._fecha_limite(caso, condiciones)
        fechas = [c.fecha for c in cuotas]
        total = sum((c.monto for c in cuotas), start=Decimal(0))

        if len(cuotas) > max_cuotas:
            if max_cuotas == 1:
                return _rechazo(
                    "En este caso solo se permite el pago total, en una sola fecha.",
                    alternativa="Propón un único pago por el saldo completo.",
                )
            return _rechazo(
                f"Se permiten máximo {max_cuotas} cuotas.",
                alternativa=f"Propón hasta {max_cuotas}.",
            )
        if min(fechas) < caso.hoy:
            return _rechazo("Las fechas de pago no pueden estar en el pasado.")
        if max(fechas) > fecha_limite:
            return _rechazo(
                f"El plazo máximo es de {condiciones.max_dias_plazo} días.",
                alternativa=f"El último pago debe ser a más tardar el {fecha_limite.isoformat()}.",
            )
        if fechas != sorted(set(fechas)):
            return _rechazo("Las cuotas deben tener fechas distintas y en orden.")
        if total != cliente.saldo_vencido:
            return _rechazo(
                "La suma de las cuotas debe ser igual al saldo vencido.",
                saldo_vencido_usd=str(cliente.saldo_vencido),
                suma_propuesta_usd=str(total),
            )
        return None


def _rechazo(motivo: str, **detalles: Any) -> Resultado:
    return {"ok": False, "motivo": motivo, **detalles}
