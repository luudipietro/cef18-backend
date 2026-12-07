"""Casos de uso de PROFESORES y de su asignación a categorías (con vigencia)."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aplicacion.dto import AsignacionIn, ProfesorActualizar, ProfesorCrear
from app.dominio import Categoria, Persona, Profesor, ProfesorCategoria
from app.dominio.errores import NoEncontradoError, ReglaNegocioError


def listar(db: Session) -> list[Profesor]:
    return list(db.scalars(select(Profesor).join(Persona, Persona.id == Profesor.id)
                           .order_by(Persona.apellido, Persona.nombre)).unique())


def obtener(db: Session, profesor_id: int) -> Profesor:
    profesor = db.get(Profesor, profesor_id)
    if profesor is None:
        raise NoEncontradoError("Profesor inexistente")
    return profesor


def crear(db: Session, datos: ProfesorCrear) -> Profesor:
    persona = db.scalar(select(Persona).where(Persona.dni == datos.dni))
    if persona is not None and db.get(Profesor, persona.id) is not None:
        raise ReglaNegocioError(f"Ya existe un profesor con DNI {datos.dni}", 409)
    if persona is None:  # la persona puede existir ya como socio o usuario: se reutiliza sin pisar sus datos
        persona = Persona(dni=datos.dni, nombre=datos.nombre, apellido=datos.apellido, telefono=datos.telefono,
                          email=datos.email)
        db.add(persona)
        db.flush()
    profesor = Profesor(id=persona.id, fecha_alta=datos.fecha_alta or date.today())
    db.add(profesor)
    db.commit()
    db.refresh(profesor)
    return profesor


def actualizar(db: Session, profesor_id: int, datos: ProfesorActualizar) -> Profesor:
    profesor = obtener(db, profesor_id)
    otro = db.scalar(select(Persona).where(Persona.dni == datos.dni, Persona.id != profesor.id))
    if otro is not None:
        raise ReglaNegocioError(f"El DNI {datos.dni} ya pertenece a otra persona", 409)
    p = profesor.persona
    p.dni, p.nombre, p.apellido, p.telefono, p.email = (datos.dni, datos.nombre, datos.apellido, datos.telefono,
                                                       datos.email)
    db.commit()
    db.refresh(profesor)
    return profesor


def asignar_categoria(db: Session, profesor_id: int, datos: AsignacionIn) -> Profesor:
    """Una categoría puede tener varios profesores; un profesor no puede tener dos asignaciones superpuestas
    de la misma categoría."""
    profesor = obtener(db, profesor_id)
    categoria = db.get(Categoria, datos.categoria_id)
    if categoria is None:
        raise ReglaNegocioError("Categoría inexistente")
    desde = datos.fecha_desde or date.today()
    for a in profesor.asignaciones:
        if a.categoria_id == categoria.id and (a.fecha_hasta is None or a.fecha_hasta >= desde):
            raise ReglaNegocioError(f"{profesor.persona.nombre_completo} ya está asignado a {categoria.nombre} "
                                    f"desde el {a.fecha_desde:%d/%m/%Y}", 409)
    db.add(ProfesorCategoria(profesor_id=profesor.id, categoria_id=categoria.id, fecha_desde=desde))
    db.commit()
    db.refresh(profesor)
    return profesor


def cerrar_asignacion(db: Session, profesor_id: int, asignacion_id: int, fecha_hasta: date | None) -> Profesor:
    """Quita la categoría al profesor desde una fecha. No borra la asignación: las liquidaciones anteriores
    siguen mostrando quién la dirigía."""
    profesor = obtener(db, profesor_id)
    asignacion = db.get(ProfesorCategoria, asignacion_id)
    if asignacion is None or asignacion.profesor_id != profesor.id:
        raise NoEncontradoError("Asignación inexistente")
    if asignacion.fecha_hasta is not None:
        raise ReglaNegocioError("La asignación ya está cerrada", 409)
    hasta = fecha_hasta or date.today()
    if hasta < asignacion.fecha_desde:
        raise ReglaNegocioError("La fecha de cierre no puede ser anterior al inicio de la asignación")
    asignacion.fecha_hasta = hasta
    db.commit()
    db.refresh(profesor)
    return profesor


def profesores_por_categoria(db: Session, fecha: date) -> dict[int, list[str]]:
    """Nombres de los profesores que dirigían cada categoría en la fecha dada."""
    filas = db.scalars(select(ProfesorCategoria).where(
        ProfesorCategoria.fecha_desde <= fecha,
        (ProfesorCategoria.fecha_hasta.is_(None)) | (ProfesorCategoria.fecha_hasta >= fecha))).unique()
    salida: dict[int, list[str]] = {}
    for a in filas:
        salida.setdefault(a.categoria_id, []).append(a.profesor.persona.nombre_completo)
    return {k: sorted(v) for k, v in salida.items()}
