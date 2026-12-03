"""Casos de uso de USUARIOS del sistema (los administra el administrador)."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aplicacion.dto import UsuarioActualizar, UsuarioCrear
from app.dominio import Persona, Rol, Usuario
from app.dominio.errores import NoEncontradoError, ReglaNegocioError
from app.infraestructura.seguridad import hash_password


def listar(db: Session) -> list[Usuario]:
    return list(db.scalars(select(Usuario).join(Persona, Persona.id == Usuario.id)
                           .order_by(Usuario.activo.desc(), Persona.apellido, Persona.nombre)).unique())


def obtener(db: Session, usuario_id: int) -> Usuario:
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise NoEncontradoError("Usuario inexistente")
    return usuario


def _admins_activos(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Usuario).where(Usuario.rol == Rol.ADMIN, Usuario.activo)) or 0


def crear(db: Session, datos: UsuarioCrear) -> Usuario:
    if db.scalar(select(Usuario).where(Usuario.username == datos.username)) is not None:
        raise ReglaNegocioError(f"El nombre de usuario «{datos.username}» ya está en uso", 409)
    persona = db.scalar(select(Persona).where(Persona.dni == datos.dni))
    if persona is not None and persona.usuario is not None:
        raise ReglaNegocioError(f"La persona con DNI {datos.dni} ya tiene el usuario «{persona.usuario.username}»", 409)
    if persona is None:  # la persona puede existir como socio o profesor: se reutiliza
        persona = Persona(dni=datos.dni, nombre=" ".join(datos.nombre.split()), apellido=" ".join(datos.apellido.split()))
        db.add(persona)
        db.flush()
    usuario = Usuario(id=persona.id, username=datos.username, password_hash=hash_password(datos.password),
                      rol=datos.rol, activo=True)
    db.add(usuario)
    db.commit()
    db.refresh(usuario)
    return usuario


def actualizar(db: Session, usuario_id: int, datos: UsuarioActualizar, actor: Usuario) -> Usuario:
    usuario = obtener(db, usuario_id)
    if usuario.id == actor.id and datos.rol != usuario.rol:
        raise ReglaNegocioError("No podés cambiar tu propio rol", 409)
    if usuario.rol == Rol.ADMIN and datos.rol != Rol.ADMIN and usuario.activo and _admins_activos(db) <= 1:
        raise ReglaNegocioError("Debe quedar al menos un administrador activo", 409)
    usuario.persona.nombre = " ".join(datos.nombre.split())
    usuario.persona.apellido = " ".join(datos.apellido.split())
    usuario.rol = datos.rol
    db.commit()
    db.refresh(usuario)
    return usuario


def cambiar_estado(db: Session, usuario_id: int, activo: bool, actor: Usuario) -> Usuario:
    """Desactivar no borra al usuario: deja de poder ingresar y se conserva todo lo que registró."""
    usuario = obtener(db, usuario_id)
    if not activo and usuario.id == actor.id:
        raise ReglaNegocioError("No podés desactivar tu propio usuario", 409)
    if not activo and usuario.rol == Rol.ADMIN and usuario.activo and _admins_activos(db) <= 1:
        raise ReglaNegocioError("Debe quedar al menos un administrador activo", 409)
    usuario.activo = activo
    db.commit()
    db.refresh(usuario)
    return usuario


def restablecer_password(db: Session, usuario_id: int, password: str) -> Usuario:
    usuario = obtener(db, usuario_id)
    usuario.password_hash = hash_password(password)
    db.commit()
    return usuario
