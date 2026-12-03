"""COBRO (el pago) y sus tablas de aplicación a cargos y de métodos de pago."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.catalogos import Dinero


class Cobro(Base):
    __tablename__ = "cobro"

    id: Mapped[int] = mapped_column(primary_key=True)  # también es el Nº de comprobante
    socio_id: Mapped[int] = mapped_column(ForeignKey("socio.id"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    fecha_hora: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    monto_total: Mapped[Decimal] = mapped_column(Dinero)
    observaciones: Mapped[str | None] = mapped_column(String(200))

    socio = relationship("Socio", lazy="joined")
    usuario = relationship("Usuario", lazy="joined")
    lineas: Mapped[list["CobroCargo"]] = relationship(back_populates="cobro", cascade="all, delete-orphan")
    pagos: Mapped[list["CobroMetodoPago"]] = relationship(back_populates="cobro", cascade="all, delete-orphan")


class CobroCargo(Base):
    """Aplica (parte de) un cobro a un cargo. monto_cobrado es la base de la liquidación a profesores."""

    __tablename__ = "cobro_cargo"

    id: Mapped[int] = mapped_column(primary_key=True)
    cobro_id: Mapped[int] = mapped_column(ForeignKey("cobro.id"), index=True)
    cargo_id: Mapped[int] = mapped_column(ForeignKey("cargo.id"), index=True)
    monto_nominal: Mapped[Decimal] = mapped_column(Dinero)
    descuento_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(0))
    motivo_descuento: Mapped[str | None] = mapped_column(String(150))
    autorizado_por: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    monto_cobrado: Mapped[Decimal] = mapped_column(Dinero)

    cobro: Mapped[Cobro] = relationship(back_populates="lineas")
    cargo = relationship("Cargo", back_populates="aplicaciones", lazy="joined")
    autorizante = relationship("Usuario", lazy="joined")


class CobroMetodoPago(Base):
    __tablename__ = "cobro_metodo_pago"

    id: Mapped[int] = mapped_column(primary_key=True)
    cobro_id: Mapped[int] = mapped_column(ForeignKey("cobro.id"), index=True)
    metodo_pago_id: Mapped[int] = mapped_column(ForeignKey("metodo_pago.id"))
    monto: Mapped[Decimal] = mapped_column(Dinero)

    cobro: Mapped[Cobro] = relationship(back_populates="pagos")
    metodo = relationship("MetodoPago", lazy="joined")
