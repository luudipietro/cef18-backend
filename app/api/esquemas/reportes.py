"""Esquemas de salida de los reportes (solo lectura)."""
from datetime import date, datetime

from pydantic import BaseModel

from app.api.esquemas.comun import Dinero


class PeriodoOut(BaseModel):
    clave: str          # «AAAA-MM»: mes de la liquidación
    desde: date
    hasta: date
    estado: str         # CERRADA / BORRADOR / EN_CURSO


class SeguroAsegurado(BaseModel):
    fecha: date
    socio_id: int
    apellido: str
    nombre: str
    dni: str
    fecha_nacimiento: date | None
    genero: str | None
    categoria: str
    categoria_orden: int | None
    modalidad: str
    estado_seguro: str
    comprobante: str
    monto: Dinero


class Deudor(BaseModel):
    socio_id: int
    apellido: str
    nombre: str
    dni: str
    categoria: str
    categoria_orden: int | None
    adulto_nombre: str | None
    adulto_telefono: str | None
    meses: list[str]
    cantidad_cuotas: int
    deuda_cuotas: Dinero
    deuda_seguro: Dinero
    total: Dinero


class DeudoresOut(BaseModel):
    corte: str          # último mes cuya cuota cuenta como deuda
    filas: list[Deudor]


class Valor(BaseModel):
    cantidad: int
    importe: Dinero


class FilaCategoria(BaseModel):
    categoria: str
    valores: list[Valor]  # uno por período (o por liquidación), en el mismo orden


class CuotasPorPeriodoOut(BaseModel):
    periodos: list[PeriodoOut]
    filas: list[FilaCategoria]


class SocioPlanilla(BaseModel):
    socio_id: int
    apellido: str
    nombre: str
    dni: str
    categoria: str
    profesores: list[str]
    temporada: str      # 12 letras: P pagó, D debe, A anulada, F a generar
    seguro_pagadas: int
    seguro_cuotas: int
    deuda: Dinero


class LiquidacionHistorica(BaseModel):
    id: int
    clave: str
    desde: date
    hasta: date
    total: Dinero
    adelantos: Dinero
    neto: Dinero


class AdelantosProfesor(BaseModel):
    profesor: str
    valores: list[Valor]          # una por liquidación, en el mismo orden


class HistoricoLiquidacionesOut(BaseModel):
    liquidaciones: list[LiquidacionHistorica]
    filas: list[FilaCategoria]
    adelantos: list[AdelantosProfesor]


class DiaCaja(BaseModel):
    fecha: date
    estado: str
    fondo_inicial: Dinero
    ingresos: Dinero
    otros_medios: Dinero
    egresos: Dinero
    saldo: Dinero
    efectivo_contado: Dinero | None
    diferencia: Dinero | None
    cambio_despues_del_cierre: bool
    observacion: str | None


class EgresoReporte(BaseModel):
    id: int
    fecha_hora: datetime
    concepto: str
    concepto_texto: str
    persona: str | None
    detalle: str | None
    monto: Dinero
    estado: str
    motivo_anulacion: str | None
    usuario: str | None
    liquidacion: str | None   # adelanto descontado en la liquidación MM/AAAA


class IngresoPeriodo(PeriodoOut):
    cuotas: Dinero
    seguros: Dinero
    metodos: list[Dinero]     # en el orden de IngresosOut.metodos
    total: Dinero


class IngresosOut(BaseModel):
    metodos: list[str]
    filas: list[IngresoPeriodo]
