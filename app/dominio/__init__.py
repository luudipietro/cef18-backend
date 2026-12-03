"""Capa de DOMINIO: entidades del negocio, sus estados y errores de reglas de negocio.

No depende de ninguna otra capa del sistema.
"""
from app.dominio.base import Base
from app.dominio.cargos import Cargo, EstadoCargo
from app.dominio.catalogos import Arancel, Categoria, MetodoPago, Producto, ProfesorCategoria, TipoProducto
from app.dominio.cobros import Cobro, CobroCargo, CobroMetodoPago, EstadoCobro
from app.dominio.personas import ModalidadSeguro, Persona, Profesor, Rol, Socio, Usuario

__all__ = [
    "Arancel", "Base", "Cargo", "Categoria", "Cobro", "CobroCargo", "CobroMetodoPago", "EstadoCargo", "EstadoCobro",
    "MetodoPago", "ModalidadSeguro", "Persona", "Producto", "Profesor", "ProfesorCategoria", "Rol",
    "Socio", "TipoProducto", "Usuario",
]
