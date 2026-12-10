"""Controlador de la caja diaria: la consultan todos; la operan el secretario y el administrador."""
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencias import COBRADORES, TODOS, requiere
from app.api.esquemas.caja import (AperturaCajaIn, CajaDiaOut, CierreCajaIn, DevolucionOut, EgresoIn,
                                   ProfesorOpcion)
from app.api.esquemas.cobros import AnularIn
from app.aplicacion import caja as svc
from app.aplicacion.fechas import hoy_club
from app.dominio import Usuario
from app.infraestructura.db import get_db

router = APIRouter(prefix="/caja", tags=["Caja diaria"])
consulta = requiere(*TODOS)
operadores = requiere(*COBRADORES)


@router.get("", response_model=CajaDiaOut)
def dia(fecha: date | None = None, db: Session = Depends(get_db), _: Usuario = Depends(consulta)):
    """Caja de un día (hoy por defecto): fondo, cobros en efectivo, egresos, saldo y, si se cerró, el arqueo."""
    return svc.dia(db, fecha or hoy_club())


@router.post("/abrir", response_model=CajaDiaOut, status_code=201)
def abrir(datos: AperturaCajaIn, db: Session = Depends(get_db), usuario: Usuario = Depends(operadores)):
    caja = svc.abrir(db, datos.fondo_inicial, usuario)
    return svc.dia(db, caja.fecha)


@router.post("/egresos", response_model=CajaDiaOut, status_code=201)
def egreso(datos: EgresoIn, db: Session = Depends(get_db), usuario: Usuario = Depends(operadores)):
    mov = svc.registrar_egreso(db, datos, usuario)
    return svc.dia(db, datos.fecha or hoy_club())


@router.post("/egresos/{movimiento_id}/anular", response_model=CajaDiaOut)
def anular_egreso(movimiento_id: int, datos: AnularIn, db: Session = Depends(get_db),
                  usuario: Usuario = Depends(operadores)):
    mov = svc.anular_egreso(db, movimiento_id, datos.motivo, usuario)
    return svc.dia(db, svc._fecha_club(mov.fecha_hora))


@router.post("/{fecha}/cerrar", response_model=CajaDiaOut)
def cerrar(fecha: date, datos: CierreCajaIn, db: Session = Depends(get_db), usuario: Usuario = Depends(operadores)):
    svc.cerrar(db, fecha, datos, usuario)
    return svc.dia(db, fecha)


@router.get("/profesores", response_model=list[ProfesorOpcion])
def profesores(db: Session = Depends(get_db), _: Usuario = Depends(operadores)):
    """Lista corta de profesores para elegir a quién se le da un adelanto."""
    return svc.profesores(db)


@router.get("/devoluciones/{socio_id}", response_model=list[DevolucionOut])
def devoluciones(socio_id: int, db: Session = Depends(get_db), _: Usuario = Depends(consulta)):
    return [{"id": m.id, "fecha_hora": m.fecha_hora, "monto": m.monto, "detalle": m.detalle,
             "estado": m.estado.value, "usuario": svc._nombre(m.usuario)} for m in svc.devoluciones_de(db, socio_id)]
