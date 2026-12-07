"""LIQUIDACION del pago a profesores y su detalle por categoría y tipo de cuota (arancel).

La liquidación es una foto del período: guarda los montos con que se calculó, para que no cambie si después
cambian los montos por cuota de los aranceles o las categorías de los socios (regla 10).
"""
import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dominio.base import Base, Dinero


class EstadoLiquidacion(str, enum.Enum):
    BORRADOR = "BORRADOR"  # se puede recalcular
    CERRADA = "CERRADA"    # sus cuotas quedan marcadas (cargo.liquidacion_id) y ya no cambia
    ANULADA = "ANULADA"    # nunca se borra: queda con motivo, fecha y usuario


class Liquidacion(Base):
    __tablename__ = "liquidacion"
    # Una sola liquidación NO anulada por período (igual criterio que uq_cuota_vigente en cargo).
    __table_args__ = (Index("uq_liquidacion_vigente", "periodo", unique=True,
                            postgresql_where=text("estado <> 'ANULADA'")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    periodo: Mapped[date] = mapped_column(Date)       # primer día del mes liquidado (2026-12-01)
    fecha_desde: Mapped[date] = mapped_column(Date)   # día siguiente al cierre anterior
    fecha_hasta: Mapped[date] = mapped_column(Date)   # día de cierre (≈ 15, puede variar)
    estado: Mapped[EstadoLiquidacion] = mapped_column(
        Enum(EstadoLiquidacion, name="estado_liquidacion"), default=EstadoLiquidacion.BORRADOR,
        server_default=EstadoLiquidacion.BORRADOR.value, index=True)
    total: Mapped[Decimal] = mapped_column(Dinero, default=Decimal(0))

    generada_por: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    fecha_generacion: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cerrada_por: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    fecha_cierre: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_anulacion: Mapped[str | None] = mapped_column(String(200))
    anulada_por: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    fecha_anulacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Tres FK a usuario: cada relación tiene que decir cuál usa (foreign_keys), como en Cobro.
    generador = relationship("Usuario", foreign_keys=[generada_por], lazy="joined")
    cerrador = relationship("Usuario", foreign_keys=[cerrada_por], lazy="joined")
    anulador = relationship("Usuario", foreign_keys=[anulada_por], lazy="joined")
    detalles: Mapped[list["LiquidacionDetalle"]] = relationship(back_populates="liquidacion",
                                                                cascade="all, delete-orphan")
    # Cuotas liquidadas (solo lectura: se marcan con un UPDATE al cerrar).
    cuotas: Mapped[list["Cargo"]] = relationship(viewonly=True)  # noqa: F821


class LiquidacionDetalle(Base):
    """Lo que corresponde a una categoría por un tipo de cuota (arancel) en una liquidación.

    El monto de la categoría es la suma de sus filas; los profesores salen de PROFESOR_CATEGORIA vigente a
    fecha_hasta (puede haber varios o ninguno: no se reparte).
    """

    __tablename__ = "liquidacion_detalle"
    __table_args__ = (UniqueConstraint("liquidacion_id", "categoria_id", "arancel_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    liquidacion_id: Mapped[int] = mapped_column(ForeignKey("liquidacion.id"), index=True)
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categoria.id"))
    arancel_id: Mapped[int] = mapped_column(ForeignKey("arancel.id"))
    cantidad_cuotas: Mapped[int] = mapped_column(Integer, default=0)  # cuotas que quedaron PAGADAS en el período
    monto_unitario: Mapped[Decimal] = mapped_column(Dinero)  # copia de arancel.monto_profesor al liquidar
    importe_bruto: Mapped[Decimal] = mapped_column(Dinero)   # cantidad × unitario (sin descuentos)
    descuento: Mapped[Decimal] = mapped_column(Dinero)       # bruto − importe
    importe: Mapped[Decimal] = mapped_column(Dinero)         # Σ unitario × cobrado / valor de cada cuota
    total_cobrado: Mapped[Decimal] = mapped_column(Dinero)   # informativo: Σ monto_cobrado de esas cuotas

    liquidacion: Mapped[Liquidacion] = relationship(back_populates="detalles")
    categoria = relationship("Categoria", lazy="joined")
    arancel = relationship("Arancel", lazy="joined")
