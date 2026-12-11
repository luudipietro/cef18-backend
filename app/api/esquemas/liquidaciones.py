from datetime import date, datetime

from pydantic import BaseModel

from app.aplicacion.dto import LiquidacionGenerar  # noqa: F401  (contrato de entrada)
from app.api.esquemas.comun import Dinero
from app.dominio import EstadoLiquidacion


class LiquidacionResumen(BaseModel):
    id: int
    periodo: str  # AAAA-MM
    fecha_desde: date
    fecha_hasta: date
    estado: EstadoLiquidacion
    total: Dinero
    cantidad_cuotas: int
    generada_por: str
    fecha_generacion: datetime
    cerrada_por: str | None
    fecha_cierre: datetime | None


class LineaLiquidacion(BaseModel):
    arancel_id: int
    arancel: str
    cantidad_cuotas: int
    monto_unitario: Dinero
    importe_bruto: Dinero
    descuento: Dinero
    importe: Dinero
    total_cobrado: Dinero


class CategoriaLiquidacion(BaseModel):
    categoria_id: int
    categoria: str
    profesores: list[str]
    lineas: list[LineaLiquidacion]
    cantidad_cuotas: int
    importe_bruto: Dinero
    descuento: Dinero
    importe: Dinero


class AdelantoLiquidacion(BaseModel):
    id: int
    fecha_hora: datetime
    profesor_id: int
    profesor: str
    monto: Dinero
    detalle: str | None


class LiquidacionOut(LiquidacionResumen):
    categorias: list[CategoriaLiquidacion]
    advertencias: list[str]
    adelantos: list[AdelantoLiquidacion]
    total_adelantos: Dinero
    neto: Dinero
    motivo_anulacion: str | None
    anulada_por: str | None
    fecha_anulacion: datetime | None


class CuotaLiquidada(BaseModel):
    cargo_id: int
    socio_id: int
    numero_socio: int
    socio: str
    categoria_id: int
    categoria: str
    arancel: str
    periodo: str
    valor: Dinero
    cobrado: Dinero
    fecha_ultimo_cobro: date
    importe: Dinero
