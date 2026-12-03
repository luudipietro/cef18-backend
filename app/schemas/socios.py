from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.models import EstadoCargo, ModalidadSeguro
from app.schemas.catalogos import ArancelOut, CategoriaOut
from app.schemas.comun import Dinero, Esquema


class SocioBase(BaseModel):
    dni: str = Field(min_length=6, max_length=15)
    nombre: str = Field(min_length=1, max_length=80)
    apellido: str = Field(min_length=1, max_length=80)
    fecha_nacimiento: date | None = None
    genero: str | None = Field(default=None, max_length=1)
    telefono: str | None = None
    direccion: str | None = None
    email: str | None = None
    obra_social: str | None = None
    adulto_nombre: str | None = None
    adulto_telefono: str | None = None
    categoria_id: int
    arancel_id: int

    @field_validator("dni")
    @classmethod
    def dni_numerico(cls, v: str) -> str:
        v = v.replace(".", "").strip()
        if not v.isdigit():
            raise ValueError("El DNI debe contener solo números")
        return v

    @field_validator("nombre", "apellido")
    @classmethod
    def limpiar(cls, v: str) -> str:
        return " ".join(v.split())


class SocioCrear(SocioBase):
    modalidad_seguro: ModalidadSeguro = ModalidadSeguro.UNICO
    fecha_ingreso: date | None = None


class SocioActualizar(SocioBase):
    pass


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
    obra_social: str | None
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
    motivo_anulacion: str | None


class CobroResumen(BaseModel):
    id: int
    fecha_hora: datetime
    monto_total: Dinero
    usuario: str


class EstadoCuentaOut(BaseModel):
    socio: SocioOut
    anio: int
    temporada: str
    deuda: Dinero
    pendientes: list[CargoOut]
    cargos: list[CargoOut]
    cobros: list[CobroResumen]
