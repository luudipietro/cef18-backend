from pydantic import BaseModel

from app.aplicacion.dto import PasswordIn, UsuarioActualizar, UsuarioCrear  # noqa: F401  (contrato de entrada)
from app.dominio import Rol


class UsuarioAdminOut(BaseModel):
    id: int
    username: str
    rol: Rol
    activo: bool
    dni: str
    nombre: str
    apellido: str
    es_socio: bool
