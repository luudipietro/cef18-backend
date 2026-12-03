from pydantic import BaseModel

from app.models import Rol
from app.schemas.comun import Esquema


class LoginIn(BaseModel):
    username: str
    password: str


class UsuarioOut(Esquema):
    id: int
    username: str
    rol: Rol
    nombre_completo: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    usuario: UsuarioOut
