"""Dependencias de los controladores: usuario autenticado y control de acceso por rol."""
from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.infraestructura.db import get_db
from app.infraestructura.seguridad import decodificar_token
from app.dominio import Rol, Usuario

bearer = HTTPBearer(auto_error=False)


def usuario_actual(cred: HTTPAuthorizationCredentials | None = Depends(bearer),
                   db: Session = Depends(get_db)) -> Usuario:
    no_autorizado = HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesión inválida o vencida",
                                  headers={"WWW-Authenticate": "Bearer"})
    if cred is None:
        raise no_autorizado
    try:
        payload = decodificar_token(cred.credentials)
    except jwt.PyJWTError:
        raise no_autorizado from None
    usuario = db.get(Usuario, int(payload["sub"]))
    if usuario is None or not usuario.activo:
        raise no_autorizado
    return usuario


def requiere(*roles: Rol) -> Callable[..., Usuario]:
    """Uso: usuario: Usuario = Depends(requiere(Rol.SECRETARIO, Rol.ADMIN))"""

    def verificar(usuario: Usuario = Depends(usuario_actual)) -> Usuario:
        if usuario.rol not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "No tiene permisos para esta operación")
        return usuario

    return verificar


COBRADORES = (Rol.SECRETARIO, Rol.ADMIN)
TODOS = (Rol.SECRETARIO, Rol.ENCARGADO_PAGOS, Rol.ADMIN)
