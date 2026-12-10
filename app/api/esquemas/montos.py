from pydantic import BaseModel

from app.aplicacion.dto import ArancelDatos, SeguroDatos  # noqa: F401  (contrato de entrada)
from app.api.esquemas.comun import Dinero


class ArancelAdminOut(BaseModel):
    id: int
    nombre: str
    monto: Dinero
    monto_profesor: Dinero
    activo: bool
    socios_activos: int
    cuotas_pendientes: int


class SeguroAdminOut(BaseModel):
    id: int
    nombre: str
    precio_base: Dinero
    permite_cuotas: bool
    cantidad_cuotas: int
    precio_cuota: Dinero | None
    cargos_pendientes: int


class MontosOut(BaseModel):
    aranceles: list[ArancelAdminOut]
    seguro: SeguroAdminOut


class CambioMontoOut(BaseModel):
    regenerados: int  # cargos pendientes que se anularon y regeneraron con el monto nuevo
