from datetime import date, datetime

from pydantic import BaseModel

from app.aplicacion.dto import SocioActualizar, SocioCrear  # noqa: F401  (contrato de entrada)
from app.dominio import EstadoCargo, ModalidadSeguro
from app.api.esquemas.catalogos import ArancelOut, CategoriaOut
from app.api.esquemas.comun import Dinero, Esquema


class SocioOut(Esquema):
    id: int
    numero_socio: int
    dni: str
    nombre: str
    apellido: str
    fecha_nacimiento: date | None
    genero: str | None
    telefono: str | None
    direccion: str | None
    email: str | None
    adulto_nombre: str | None
    adulto_telefono: str | None
    fecha_ingreso: date
    modalidad_seguro: ModalidadSeguro
    activo: bool
    categoria: CategoriaOut
    arancel: ArancelOut


class SocioResumen(BaseModel):
    """Lo necesario para dibujar un carnet en la búsqueda."""

    id: int
    numero_socio: int
    dni: str
    nombre: str
    apellido: str
    categoria: str
    arancel: str
    activo: bool
    deuda: Dinero
    temporada: str  # 12 letras: P pagado, D debe, A anulado, F a generar
    seguro_pagadas: int  # cargos del seguro pagados
    seguro_cuotas: int   # cargos del seguro vigentes (1 = pago único, 2 = en cuotas)


class CargoOut(Esquema):
    id: int
    periodo: str | None
    detalle: str
    tipo: str
    monto_total: Dinero
    monto_aplicado: Dinero
    saldo: Dinero
    estado: EstadoCargo
    fecha_generacion: datetime
    arancel_id: int | None
    motivo_anulacion: str | None


class CobroResumen(BaseModel):
    id: int
    fecha_hora: datetime
    monto_total: Dinero
    conceptos: str
    estado: str
    usuario: str


class EstadoCuentaOut(BaseModel):
    socio: SocioOut
    anio: int
    temporada: str
    deuda: Dinero
    seguro_pagadas: int
    seguro_cuotas: int
    pendientes: list[CargoOut]
    cargos: list[CargoOut]
    cobros: list[CobroResumen]
