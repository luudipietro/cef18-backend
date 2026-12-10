"""Datos de entrada de los casos de uso (comandos). La capa API los recibe y los pasa a la aplicación."""
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.dominio import ConceptoEgreso, ModalidadSeguro, Rol


class DatosSocio(BaseModel):
    dni: str = Field(min_length=6, max_length=15)
    nombre: str = Field(min_length=1, max_length=80)
    apellido: str = Field(min_length=1, max_length=80)
    fecha_nacimiento: date | None = None
    genero: str | None = Field(default=None, max_length=1)
    telefono: str | None = None
    direccion: str | None = None
    email: str | None = None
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


class SocioCrear(DatosSocio):
    modalidad_seguro: ModalidadSeguro = ModalidadSeguro.UNICO
    fecha_ingreso: date | None = None


class SocioActualizar(DatosSocio):
    # Si se informa y cambia, se rehacen los cargos del seguro (solo si todavía no tiene pagos)
    modalidad_seguro: ModalidadSeguro | None = None
    # Si se informa y cambia: hacia atrás genera las cuotas que faltaban; hacia adelante anula las pendientes previas
    fecha_ingreso: date | None = None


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
    # Cobro de otro día (no se cargó en el momento): se registra con esa fecha y el motivo queda guardado.
    fecha_hora: datetime | None = None
    motivo_fecha: str | None = Field(default=None, max_length=200)


class CambioFechaIn(BaseModel):
    fecha_hora: datetime   # sin zona horaria = hora del club
    motivo: str = Field(min_length=3, max_length=200)


class AperturaCajaIn(BaseModel):
    fondo_inicial: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class EgresoIn(BaseModel):
    concepto: ConceptoEgreso
    monto: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    fecha: date | None = None          # por defecto hoy; un día anterior para un egreso olvidado
    detalle: str | None = Field(default=None, max_length=200)
    profesor_id: int | None = None     # obligatorio en un adelanto
    socio_id: int | None = None        # obligatorio en una devolución


class CierreCajaIn(BaseModel):
    efectivo_contado: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    observacion: str | None = Field(default=None, max_length=300)


class ArancelDatos(BaseModel):
    nombre: str = Field(min_length=1, max_length=40)
    monto: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    monto_profesor: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    activo: bool = True

    @field_validator("nombre")
    @classmethod
    def limpiar(cls, v: str) -> str:
        return " ".join(v.split())


class SeguroDatos(BaseModel):
    precio_base: Decimal = Field(gt=0, max_digits=12, decimal_places=2)   # pago único
    precio_cuota: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)


class UsuarioCrear(BaseModel):
    dni: str = Field(min_length=6, max_length=15)
    nombre: str = Field(min_length=1, max_length=80)
    apellido: str = Field(min_length=1, max_length=80)
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=72)
    rol: Rol

    @field_validator("dni")
    @classmethod
    def dni_numerico(cls, v: str) -> str:
        v = v.replace(".", "").strip()
        if not v.isdigit():
            raise ValueError("El DNI debe contener solo números")
        return v

    @field_validator("username")
    @classmethod
    def minusculas(cls, v: str) -> str:
        return v.strip().lower()


class UsuarioActualizar(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)
    apellido: str = Field(min_length=1, max_length=80)
    rol: Rol


class PasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=72)


class DatosProfesor(BaseModel):
    dni: str = Field(min_length=6, max_length=15)
    nombre: str = Field(min_length=1, max_length=80)
    apellido: str = Field(min_length=1, max_length=80)
    telefono: str | None = None
    email: str | None = None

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


class ProfesorCrear(DatosProfesor):
    fecha_alta: date | None = None


class ProfesorActualizar(DatosProfesor):
    pass


class AsignacionIn(BaseModel):
    categoria_id: int
    fecha_desde: date | None = None  # por defecto, hoy


class CerrarAsignacionIn(BaseModel):
    fecha_hasta: date | None = None  # por defecto, hoy (último día en que dirige la categoría)


class LiquidacionGenerar(BaseModel):
    periodo: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")  # mes que se liquida, AAAA-MM
    fecha_hasta: date                                          # día de cierre: entran los cobros hasta ese día
    fecha_desde: date | None = None                            # por defecto, el día siguiente al último cierre

