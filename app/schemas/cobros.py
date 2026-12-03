from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.comun import Dinero


class LineaCobroIn(BaseModel):
    cargo_id: int
    # Si se omite, se cancela el saldo completo del cargo.
    monto_nominal: Decimal | None = Field(default=None, gt=0)
    descuento_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    motivo_descuento: str | None = None
    autorizado_por: int | None = None


class PagoIn(BaseModel):
    metodo_pago_id: int
    monto: Decimal = Field(gt=0)


class CobroIn(BaseModel):
    socio_id: int
    lineas: list[LineaCobroIn] = Field(min_length=1)
    pagos: list[PagoIn] = Field(min_length=1)
    observaciones: str | None = None


class LineaComprobante(BaseModel):
    cargo_id: int
    concepto: str
    monto_nominal: Dinero
    descuento_pct: Dinero
    motivo_descuento: str | None
    autorizado_por: str | None
    monto_cobrado: Dinero


class PagoComprobante(BaseModel):
    metodo: str
    monto: Dinero


class ComprobanteOut(BaseModel):
    numero: str
    cobro_id: int
    fecha_hora: datetime
    socio_id: int
    numero_socio: int
    socio: str
    dni: str
    categoria: str
    arancel: str
    atendio: str
    lineas: list[LineaComprobante]
    pagos: list[PagoComprobante]
    total: Dinero
    total_en_letras: str


class GenerarMensualIn(BaseModel):
    periodo: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class CuotaAdelantadaIn(GenerarMensualIn):
    socio_id: int


class AnularIn(BaseModel):
    motivo: str = Field(min_length=3, max_length=200)


class GenerarMensualOut(BaseModel):
    periodo: str
    generados: int
    ya_existentes: int


class AutorizanteOut(BaseModel):
    id: int
    nombre: str
