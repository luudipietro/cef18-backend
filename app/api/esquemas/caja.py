from datetime import date, datetime

from pydantic import BaseModel

from app.aplicacion.dto import AperturaCajaIn, CierreCajaIn, EgresoIn  # noqa: F401  (contratos de entrada)
from app.api.esquemas.comun import Dinero


class MovimientoOut(BaseModel):
    tipo: str                      # COBRO (ingreso en efectivo) o EGRESO
    id: int
    fecha_hora: datetime
    monto: Dinero                  # positivo = entra; negativo = sale
    concepto: str | None = None    # GASTO / ADELANTO / DEVOLUCION
    descripcion: str
    detalle: str | None
    estado: str
    motivo_anulacion: str | None
    usuario: str | None
    anulable: bool
    descontado: bool = False       # adelanto ya descontado en una liquidación cerrada
    fecha_registro: datetime | None  # egreso cargado otro día (olvidado)


class CobroDelDia(BaseModel):
    """Una fila por cargo cobrado en el día (todos los medios de pago)."""
    cobro_id: int
    fecha_hora: datetime
    socio_id: int
    socio: str
    numero_socio: int
    categoria: str
    categoria_orden: int | None
    concepto: str
    concepto_orden: str
    importe: Dinero
    metodos: str
    efectivo: bool                 # todo el cobro fue en efectivo
    estado: str
    usuario: str | None


class OtroMedio(BaseModel):
    metodo: str
    cantidad: int
    total: Dinero


class CierreOut(BaseModel):
    efectivo_contado: Dinero
    saldo_esperado: Dinero
    diferencia: Dinero
    observacion: str | None
    cerrada_por: str | None
    fecha_cierre: datetime
    diferencia_actual: Dinero


class CambioPosterior(BaseModel):
    fecha_hora: datetime
    usuario: str | None
    monto: Dinero
    texto: str


class CajaDiaOut(BaseModel):
    fecha: date
    es_hoy: bool
    estado: str                    # SIN_ABRIR / ABIERTA / CERRADA
    fondo_inicial: Dinero
    ingresos: Dinero
    egresos: Dinero
    saldo: Dinero
    abierta_por: str | None
    fecha_apertura: datetime | None
    movimientos: list[MovimientoOut]
    cobros: list[CobroDelDia]
    otros_medios: list[OtroMedio]
    dias_sin_cerrar: list[date]
    cierre: CierreOut | None
    cambios_posteriores: list[CambioPosterior]


class ProfesorOpcion(BaseModel):
    id: int
    nombre: str


class DevolucionOut(BaseModel):
    id: int
    fecha_hora: datetime
    monto: Dinero
    detalle: str | None
    estado: str
    usuario: str | None
