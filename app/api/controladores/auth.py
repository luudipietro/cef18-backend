"""Controlador de autenticación."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infraestructura import limite_login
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
    espera = limite_login.segundos_de_bloqueo(datos.username)
    if espera:
        # Igual para usuarios existentes o no: no revela cuáles existen
        minutos = -(-espera // 60)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Demasiados intentos fallidos. Probá de nuevo en {minutos} "
                            f"minuto{'s' if minutos > 1 else ''} o pedile al administrador que revise tu contraseña.",
                            headers={"Retry-After": str(espera)})
    usuario = db.scalar(select(Usuario).where(Usuario.username == datos.username.strip().lower()))
    if usuario is None or not usuario.activo or not verificar_password(datos.password, usuario.password_hash):
        limite_login.registrar_fallo(datos.username)
        # Mismo mensaje en ambos casos: no revela si el usuario existe
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario o contraseña incorrectos")
    limite_login.registrar_exito(datos.username)
    return TokenOut(access_token=crear_token(usuario.id, usuario.rol.value), usuario=usuario_out(usuario))


@router.get("/me", response_model=UsuarioOut)
def me(usuario: Usuario = Depends(usuario_actual)):
    return usuario_out(usuario)
