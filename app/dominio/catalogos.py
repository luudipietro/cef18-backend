"""Catálogos: categorías, aranceles, productos y métodos de pago."""
import enum
from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, Date, Enum, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dominio.base import Base, Dinero


class TipoProducto(str, enum.Enum):
    """Conceptos que cobra el sistema (alcance de la PS: cuotas sociales y seguros)."""

    CUOTA = "CUOTA"
    SEGURO = "SEGURO"


class Categoria(Base):
    """Categoría deportiva. Entidad propia: un socio puede jugar fuera de su año de nacimiento."""

    __tablename__ = "categoria"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40), unique=True)
    anio_referencia: Mapped[int | None] = mapped_column(Integer)


class ProfesorCategoria(Base):
    __tablename__ = "profesor_categoria"

    id: Mapped[int] = mapped_column(primary_key=True)
    profesor_id: Mapped[int] = mapped_column(ForeignKey("profesor.id"))
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categoria.id"))
    fecha_desde: Mapped[date] = mapped_column(Date)
    fecha_hasta: Mapped[date | None] = mapped_column(Date)

    profesor = relationship("Profesor", back_populates="asignaciones", lazy="joined")
    categoria = relationship("Categoria", lazy="joined")

    def vigente_en(self, fecha: date) -> bool:
        return self.fecha_desde <= fecha and (self.fecha_hasta is None or self.fecha_hasta >= fecha)


class Arancel(Base):
    """Monto FIJO de la cuota social (solo aplica a la cuota, no a otros productos)."""

    __tablename__ = "arancel"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40), unique=True)
    monto: Mapped[Decimal] = mapped_column(Dinero)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Lo que se le paga a los profesores por cada cuota de este tipo cobrada (regla 10).
    monto_profesor: Mapped[Decimal] = mapped_column(Dinero, default=0, server_default="0")


class Producto(Base):
    """Concepto cobrable. Para CUOTA el monto lo define el arancel del socio."""

    __tablename__ = "producto"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(80))
    tipo: Mapped[TipoProducto] = mapped_column(Enum(TipoProducto, name="tipo_producto"), index=True)
    precio_base: Mapped[Decimal] = mapped_column(Dinero, default=Decimal(0))
    permite_cuotas: Mapped[bool] = mapped_column(Boolean, default=False)
    cantidad_cuotas: Mapped[int] = mapped_column(Integer, default=1)
    precio_cuota: Mapped[Decimal | None] = mapped_column(Dinero)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class MetodoPago(Base):
    __tablename__ = "metodo_pago"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40), unique=True)
    es_efectivo: Mapped[bool] = mapped_column(Boolean, default=False)
    recargo_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(0))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
