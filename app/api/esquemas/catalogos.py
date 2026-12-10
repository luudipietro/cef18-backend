from app.dominio import TipoProducto
from app.api.esquemas.comun import Dinero, Esquema


class CategoriaOut(Esquema):
    id: int
    nombre: str
    anio_referencia: int | None


class ArancelOut(Esquema):
    id: int
    nombre: str
    monto: Dinero
    monto_profesor: Dinero


class ProductoOut(Esquema):
    id: int
    nombre: str
    tipo: TipoProducto
    precio_base: Dinero
    permite_cuotas: bool
    cantidad_cuotas: int
    precio_cuota: Dinero | None


class MetodoPagoOut(Esquema):
    id: int
    nombre: str
    es_efectivo: bool
