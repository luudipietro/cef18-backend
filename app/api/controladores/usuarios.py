"""Controlador de gestión de usuarios: solo para el administrador."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencias import requiere
from app.api.esquemas.usuarios import PasswordIn, UsuarioActualizar, UsuarioAdminOut, UsuarioCrear
from app.aplicacion import usuarios as svc
from app.dominio import Rol, Usuario
from app.infraestructura.db import get_db

router = APIRouter(prefix="/usuarios", tags=["Usuarios"])
solo_admin = requiere(Rol.ADMIN)


def usuario_out(u: Usuario) -> UsuarioAdminOut:
    p = u.persona
    return UsuarioAdminOut(id=u.id, username=u.username, rol=u.rol, activo=u.activo, dni=p.dni, nombre=p.nombre,
                           apellido=p.apellido, es_socio=p.socio is not None)


@router.get("", response_model=list[UsuarioAdminOut])
def listar(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return [usuario_out(u) for u in svc.listar(db)]


@router.post("", response_model=UsuarioAdminOut, status_code=201)
def crear(datos: UsuarioCrear, db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return usuario_out(svc.crear(db, datos))


@router.put("/{usuario_id}", response_model=UsuarioAdminOut)
def actualizar(usuario_id: int, datos: UsuarioActualizar, db: Session = Depends(get_db),
               actor: Usuario = Depends(solo_admin)):
    return usuario_out(svc.actualizar(db, usuario_id, datos, actor))


@router.post("/{usuario_id}/desactivar", response_model=UsuarioAdminOut)
def desactivar(usuario_id: int, db: Session = Depends(get_db), actor: Usuario = Depends(solo_admin)):
    return usuario_out(svc.cambiar_estado(db, usuario_id, False, actor))


@router.post("/{usuario_id}/activar", response_model=UsuarioAdminOut)
def activar(usuario_id: int, db: Session = Depends(get_db), actor: Usuario = Depends(solo_admin)):
    return usuario_out(svc.cambiar_estado(db, usuario_id, True, actor))


@router.post("/{usuario_id}/password", status_code=204)
def restablecer_password(usuario_id: int, datos: PasswordIn, db: Session = Depends(get_db),
                         _: Usuario = Depends(solo_admin)):
    svc.restablecer_password(db, usuario_id, datos.password)
