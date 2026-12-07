"""Controlador de profesores y de sus categorías. Los administra el administrador; el encargado de pagos los
consulta (los necesita para la liquidación)."""
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencias import requiere
from app.api.esquemas.profesores import (AsignacionIn, AsignacionOut, CerrarAsignacionIn, ProfesorActualizar,
                                         ProfesorCrear, ProfesorOut)
from app.aplicacion import profesores as svc
from app.dominio import Profesor, Rol, Usuario
from app.infraestructura.db import get_db

router = APIRouter(prefix="/profesores", tags=["Profesores"])
solo_admin = requiere(Rol.ADMIN)
consulta = requiere(Rol.ADMIN, Rol.ENCARGADO_PAGOS)


def profesor_out(prof: Profesor) -> ProfesorOut:
    p, hoy = prof.persona, date.today()
    asignaciones = [AsignacionOut(id=a.id, categoria_id=a.categoria_id, categoria=a.categoria.nombre,
                                  fecha_desde=a.fecha_desde, fecha_hasta=a.fecha_hasta, vigente=a.vigente_en(hoy))
                    for a in prof.asignaciones]
    return ProfesorOut(id=prof.id, dni=p.dni, nombre=p.nombre, apellido=p.apellido, telefono=p.telefono,
                       email=p.email, fecha_alta=prof.fecha_alta, asignaciones=asignaciones,
                       categorias_vigentes=sorted(a.categoria for a in asignaciones if a.vigente))


@router.get("", response_model=list[ProfesorOut])
def listar(db: Session = Depends(get_db), _: Usuario = Depends(consulta)):
    return [profesor_out(p) for p in svc.listar(db)]


@router.get("/{profesor_id}", response_model=ProfesorOut)
def obtener(profesor_id: int, db: Session = Depends(get_db), _: Usuario = Depends(consulta)):
    return profesor_out(svc.obtener(db, profesor_id))


@router.post("", response_model=ProfesorOut, status_code=201)
def crear(datos: ProfesorCrear, db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return profesor_out(svc.crear(db, datos))


@router.put("/{profesor_id}", response_model=ProfesorOut)
def actualizar(profesor_id: int, datos: ProfesorActualizar, db: Session = Depends(get_db),
               _: Usuario = Depends(solo_admin)):
    return profesor_out(svc.actualizar(db, profesor_id, datos))


@router.post("/{profesor_id}/categorias", response_model=ProfesorOut)
def asignar_categoria(profesor_id: int, datos: AsignacionIn, db: Session = Depends(get_db),
                      _: Usuario = Depends(solo_admin)):
    return profesor_out(svc.asignar_categoria(db, profesor_id, datos))


@router.post("/{profesor_id}/categorias/{asignacion_id}/cerrar", response_model=ProfesorOut)
def cerrar_asignacion(profesor_id: int, asignacion_id: int, datos: CerrarAsignacionIn,
                      db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return profesor_out(svc.cerrar_asignacion(db, profesor_id, asignacion_id, datos.fecha_hasta))
