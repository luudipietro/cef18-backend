"""Modelo: entidades del dominio (SQLAlchemy). Ver Documento de Diseño, sección 3."""
from app.models.cargos import Cargo, EstadoCargo
from app.models.catalogos import Arancel, Categoria, MetodoPago, Producto, ProfesorCategoria, TipoProducto
from app.models.cobros import Cobro, CobroCargo, CobroMetodoPago
from app.models.personas import ModalidadSeguro, Persona, Profesor, Rol, Socio, Usuario

__all__ = [
    "Arancel", "Cargo", "Categoria", "Cobro", "CobroCargo", "CobroMetodoPago", "EstadoCargo",
    "MetodoPago", "ModalidadSeguro", "Persona", "Producto", "Profesor", "ProfesorCategoria", "Rol",
    "Socio", "TipoProducto", "Usuario",
]
