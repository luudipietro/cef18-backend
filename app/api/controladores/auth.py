"""Controlador de autenticación."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infraestructura.db import get_db
from app.api.dependencias import usuario_actual
from app.infraestructura.seguridad import crear_token, verificar_password
from app.dominio import Usuario
from app.api.esquemas.auth import LoginIn, TokenOut, UsuarioOut

router = APIRouter(prefix="/auth", tags=["Autenticación"])


def usuario_out(u: Usuario) -> UsuarioOut:
    return UsuarioOut(id=u.id, username=u.username, rol=u.rol, nombre_completo=u.persona.nombre_completo)


@router.post("/login", response_model=TokenOut)
def login(datos: LoginIn, db: Session = Depends(get_db)):
    usuario = db.scalar(select(Usuario).where(Usuario.username == datos.username.strip().lower()))
    if usuario is None or not usuario.activo or not verificar_password(datos.password, usuario.password_hash):
        # Mismo mensaje en ambos casos: no revela si el usuario existe
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario o contraseña incorrectos")
    return TokenOut(access_token=crear_token(usuario.id, usuario.rol.value), usuario=usuario_out(usuario))


@router.get("/me", response_model=UsuarioOut)
def me(usuario: Usuario = Depends(usuario_actual)):
    return usuario_out(usuario)
