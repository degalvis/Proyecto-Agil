"""Acceso a los datos mock: lee clientes desde JSON y guarda en memoria lo que registra el agente.

En producción sería el CRM/sistema de facturación; aquí basta un archivo y listas en memoria.
"""

import json
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from proyecto_agil.config import ConfigError
from proyecto_agil.models import Cliente, Escalamiento, MotivoEscalamiento, PromesaPago

_ClientesAdapter = TypeAdapter(list[Cliente])


class RepositorioClientes:
    def __init__(self, clientes: list[Cliente]) -> None:
        self._clientes = {cliente.id: cliente for cliente in clientes}
        self.promesas: list[PromesaPago] = []
        self.escalamientos: list[Escalamiento] = []

    @classmethod
    def desde_json(cls, ruta: Path) -> "RepositorioClientes":
        """Carga y valida los clientes; falla con un mensaje claro si el archivo es inválido."""
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            return cls(_ClientesAdapter.validate_python(datos))
        except FileNotFoundError:
            raise ConfigError(f"No se encontró el archivo de clientes: {ruta}") from None
        except (json.JSONDecodeError, ValidationError) as exc:
            raise ConfigError(f"Archivo de clientes inválido ({ruta}):\n{exc}") from None

    def listar(self) -> list[Cliente]:
        return list(self._clientes.values())

    def obtener(self, cliente_id: str) -> Cliente:
        return self._clientes[cliente_id]

    def registrar_promesa(self, promesa: PromesaPago) -> None:
        self.promesas.append(promesa)

    def registrar_escalamiento(
        self, cliente_id: str, motivo: MotivoEscalamiento, resumen: str
    ) -> Escalamiento:
        escalamiento = Escalamiento(
            numero_caso=f"ESC-{len(self.escalamientos) + 1:04d}",
            cliente_id=cliente_id,
            motivo=motivo,
            resumen=resumen,
        )
        self.escalamientos.append(escalamiento)
        return escalamiento
