from pydantic import BaseModel

from app.dominio import Rol
from app.api.esquemas.comun import Esquema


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
