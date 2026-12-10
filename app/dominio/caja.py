"""CAJA diaria y sus MOVIMIENTOS (egresos).

Los ingresos no se guardan aparte: son los cobros VIGENTES del día por la parte pagada en efectivo. Así, anular un
cobro o cambiarle la fecha se refleja solo en la caja, aunque ese día ya esté cerrado (se recalcula).
"""
import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Enum, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dominio.base import Base, Dinero


class EstadoCaja(str, enum.Enum):
    ABIERTA = "ABIERTA"
    CERRADA = "CERRADA"   # arqueada: guarda la foto del cierre; si después cambia algo, se recalcula y se muestra


class Caja(Base):
    """Una caja por día: se abre con un fondo fijo y se cierra contando el efectivo."""

    __tablename__ = "caja"

    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[date] = mapped_column(Date, unique=True)
    fondo_inicial: Mapped[Decimal] = mapped_column(Dinero)
    abierta_por: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    fecha_apertura: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    estado: Mapped[EstadoCaja] = mapped_column(Enum(EstadoCaja, name="estado_caja"), default=EstadoCaja.ABIERTA,
                                               server_default=EstadoCaja.ABIERTA.value)
    # Cierre y arqueo (foto del momento del cierre)
    efectivo_contado: Mapped[Decimal | None] = mapped_column(Dinero)
    saldo_esperado: Mapped[Decimal | None] = mapped_column(Dinero)
    diferencia: Mapped[Decimal | None] = mapped_column(Dinero)
    observacion: Mapped[str | None] = mapped_column(String(300))
    cerrada_por: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    fecha_cierre: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    abridor = relationship("Usuario", foreign_keys=[abierta_por], lazy="joined")
    cerrador = relationship("Usuario", foreign_keys=[cerrada_por], lazy="joined")


class ConceptoEgreso(str, enum.Enum):
    GASTO = "GASTO"
    ADELANTO = "ADELANTO"        # a un profesor: se descuenta en la liquidación siguiente
    DEVOLUCION = "DEVOLUCION"    # a un socio: no toca sus cuotas (para eso se anula el cobro)


class EstadoMovimiento(str, enum.Enum):
    VIGENTE = "VIGENTE"
    ANULADO = "ANULADO"          # cargado por error: nunca se borra


class MovimientoCaja(Base):
    """Egreso de efectivo de la caja del día de fecha_hora (hora del club)."""

    __tablename__ = "movimiento_caja"

    id: Mapped[int] = mapped_column(primary_key=True)
    fecha_hora: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    concepto: Mapped[ConceptoEgreso] = mapped_column(Enum(ConceptoEgreso, name="concepto_egreso"))
    monto: Mapped[Decimal] = mapped_column(Dinero)
    detalle: Mapped[str | None] = mapped_column(String(200))
    profesor_id: Mapped[int | None] = mapped_column(ForeignKey("profesor.id"), index=True)
    socio_id: Mapped[int | None] = mapped_column(ForeignKey("socio.id"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    fecha_registro: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    estado: Mapped[EstadoMovimiento] = mapped_column(
        Enum(EstadoMovimiento, name="estado_movimiento"), default=EstadoMovimiento.VIGENTE,
        server_default=EstadoMovimiento.VIGENTE.value)
    motivo_anulacion: Mapped[str | None] = mapped_column(String(200))
    fecha_anulacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    anulado_por: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    # Adelanto descontado en una liquidación cerrada (se libera si la liquidación se anula)
    liquidacion_id: Mapped[int | None] = mapped_column(ForeignKey("liquidacion.id"), index=True)

    profesor = relationship("Profesor", lazy="joined")
    socio = relationship("Socio", lazy="joined")
    usuario = relationship("Usuario", foreign_keys=[usuario_id], lazy="joined")
    anulador = relationship("Usuario", foreign_keys=[anulado_por], lazy="joined")
