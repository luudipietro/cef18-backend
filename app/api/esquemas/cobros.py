from datetime import datetime
from pydantic import BaseModel, Field

from app.aplicacion.dto import CambioFechaIn, CobroIn, LineaCobroIn, PagoIn  # noqa: F401  (contrato de entrada)
from app.api.esquemas.comun import Dinero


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


class CambioFechaOut(BaseModel):
    fecha_anterior: datetime
    fecha_nueva: datetime
    motivo: str
    al_registrar: bool
    usuario: str
    fecha_hora: datetime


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
    estado: str
    motivo_anulacion: str | None
    fecha_anulacion: datetime | None
    anulado_por: str | None
    cambios_fecha: list[CambioFechaOut]


class CobroResumen(BaseModel):
    id: int
    numero: str
    fecha_hora: datetime
    socio_id: int
    numero_socio: int
    socio: str
    conceptos: str
    metodos: str
    monto_total: Dinero
    estado: str
    atendio: str
    fecha_corregida: bool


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
