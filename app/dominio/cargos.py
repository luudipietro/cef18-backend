"""CARGO: la deuda del socio, independiente de si ya se cobró."""
import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dominio.base import Base, Dinero


class EstadoCargo(str, enum.Enum):
    PENDIENTE = "PENDIENTE"
    PARCIAL = "PARCIAL"
    PAGADO = "PAGADO"
    ANULADO = "ANULADO"


class Cargo(Base):
    __tablename__ = "cargo"
    # Una sola cuota VIGENTE por socio y período: si se anula, el período puede volver a generarse.
    # (Los NULL de periodo —el seguro— no colisionan en PostgreSQL.)
    __table_args__ = (Index("uq_cuota_vigente", "socio_id", "producto_id", "periodo", unique=True,
                            postgresql_where=text("estado <> 'ANULADO'")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    socio_id: Mapped[int] = mapped_column(ForeignKey("socio.id"), index=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("producto.id"))
    periodo: Mapped[str | None] = mapped_column(String(7))  # "AAAA-MM" para cuotas
    detalle: Mapped[str] = mapped_column(String(120))
    monto_total: Mapped[Decimal] = mapped_column(Dinero)
    estado: Mapped[EstadoCargo] = mapped_column(Enum(EstadoCargo, name="estado_cargo"),
                                                default=EstadoCargo.PENDIENTE, index=True)
    fecha_generacion: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    motivo_anulacion: Mapped[str | None] = mapped_column(String(200))
    fecha_anulacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    anulado_por: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    # Tipo de cuota con que se generó (regla 9). NULL en los seguros.
    arancel_id: Mapped[int | None] = mapped_column(ForeignKey("arancel.id"), nullable=True)
    # Liquidación a profesores que la incluyó (NULL = todavía no liquidada). Solo cuotas PAGADAS.
    liquidacion_id: Mapped[int | None] = mapped_column(ForeignKey("liquidacion.id"), nullable=True, index=True)
    
    producto = relationship("Producto", lazy="joined")
    arancel = relationship("Arancel", lazy='joined')
    aplicaciones: Mapped[list["CobroCargo"]] = relationship(back_populates="cargo")  # noqa: F821

    @property
    def monto_aplicado(self) -> Decimal:
        """Suma de lo que los cobros vigentes cubrieron de esta deuda (monto nominal)."""
        return sum((a.monto_nominal for a in self.aplicaciones if a.cobro.estado.value != "ANULADO"), Decimal(0))

    @property
    def saldo(self) -> Decimal:
        if self.estado == EstadoCargo.ANULADO:
            return Decimal(0)
        return max(self.monto_total - self.monto_aplicado, Decimal(0))
