"""Persona y sus subtipos (herencia 1:1: la PK del subtipo es FK a persona)."""
import enum
from datetime import date

from sqlalchemy import Boolean, Date, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dominio.base import Base


class Rol(str, enum.Enum):
    SECRETARIO = "SECRETARIO"
    ENCARGADO_PAGOS = "ENCARGADO_PAGOS"
    ADMIN = "ADMIN"


class ModalidadSeguro(str, enum.Enum):
    UNICO = "UNICO"      # pago único
    CUOTAS = "CUOTAS"    # en cuotas (según el producto seguro)


class Persona(Base):
    __tablename__ = "persona"

    id: Mapped[int] = mapped_column(primary_key=True)
    dni: Mapped[str] = mapped_column(String(15), unique=True, index=True)
    nombre: Mapped[str] = mapped_column(String(80))
    apellido: Mapped[str] = mapped_column(String(80), index=True)
    fecha_nacimiento: Mapped[date | None] = mapped_column(Date)
    genero: Mapped[str | None] = mapped_column(String(1))
    telefono: Mapped[str | None] = mapped_column(String(30))
    direccion: Mapped[str | None] = mapped_column(String(150))
    email: Mapped[str | None] = mapped_column(String(120))

    socio: Mapped["Socio | None"] = relationship(back_populates="persona", uselist=False)
    usuario: Mapped["Usuario | None"] = relationship(back_populates="persona", uselist=False)

    @property
    def nombre_completo(self) -> str:
        return f"{self.apellido.upper()}, {self.nombre}"


class Socio(Base):
    __tablename__ = "socio"

    id: Mapped[int] = mapped_column(ForeignKey("persona.id"), primary_key=True)
    numero_socio: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    fecha_ingreso: Mapped[date] = mapped_column(Date)
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categoria.id"))
    arancel_id: Mapped[int] = mapped_column(ForeignKey("arancel.id"))
    modalidad_seguro: Mapped[ModalidadSeguro] = mapped_column(
        Enum(ModalidadSeguro, name="modalidad_seguro"), default=ModalidadSeguro.UNICO)
    # Contacto del adulto responsable (los socios suelen ser menores)
    adulto_nombre: Mapped[str | None] = mapped_column(String(120))
    adulto_telefono: Mapped[str | None] = mapped_column(String(30))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    fecha_baja: Mapped[date | None] = mapped_column(Date)

    persona: Mapped[Persona] = relationship(back_populates="socio", lazy="joined")
    categoria: Mapped["Categoria"] = relationship(lazy="joined")  # noqa: F821
    arancel: Mapped["Arancel"] = relationship(lazy="joined")  # noqa: F821


class Profesor(Base):
    __tablename__ = "profesor"

    id: Mapped[int] = mapped_column(ForeignKey("persona.id"), primary_key=True)
    fecha_alta: Mapped[date] = mapped_column(Date)

    persona: Mapped[Persona] = relationship(lazy="joined")
    # Categorías que dirige, con vigencia. Una asignación no se borra ni se edita hacia atrás: se cierra.
    asignaciones: Mapped[list["ProfesorCategoria"]] = relationship(  # noqa: F821
        back_populates="profesor", order_by="ProfesorCategoria.fecha_desde")


class Usuario(Base):
    __tablename__ = "usuario"

    id: Mapped[int] = mapped_column(ForeignKey("persona.id"), primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    rol: Mapped[Rol] = mapped_column(Enum(Rol, name="rol_usuario"))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)

    persona: Mapped[Persona] = relationship(back_populates="usuario", lazy="joined")
