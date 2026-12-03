"""Datos de entrada de los casos de uso (comandos). La capa API los recibe y los pasa a la aplicación."""
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.dominio import ModalidadSeguro, Rol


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
