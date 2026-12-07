from datetime import date

from pydantic import BaseModel

from app.aplicacion.dto import AsignacionIn, CerrarAsignacionIn, ProfesorActualizar, ProfesorCrear  # noqa: F401


class AsignacionOut(BaseModel):
    id: int
    categoria_id: int
    categoria: str
    fecha_desde: date
    fecha_hasta: date | None
    vigente: bool


class ProfesorOut(BaseModel):
    id: int
    dni: str
    nombre: str
    apellido: str
    telefono: str | None
    email: str | None
    fecha_alta: date
    asignaciones: list[AsignacionOut]
    categorias_vigentes: list[str]
