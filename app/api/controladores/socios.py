"""Controlador de socios: valida, autoriza por rol y delega en services/socios.py."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.infraestructura.db import get_db
from app.api.dependencias import COBRADORES, TODOS, requiere
from app.dominio import Cargo, Socio, Usuario
from app.api.esquemas.socios import CargoOut, EstadoCuentaOut, SocioActualizar, SocioCrear, SocioOut, SocioResumen
from app.aplicacion import socios as svc

router = APIRouter(prefix="/socios", tags=["Socios"])


def socio_out(s: Socio) -> SocioOut:
    p = s.persona
    return SocioOut(id=s.id, numero_socio=s.numero_socio, dni=p.dni, nombre=p.nombre, apellido=p.apellido,
                    fecha_nacimiento=p.fecha_nacimiento, genero=p.genero, telefono=p.telefono,
                    direccion=p.direccion, email=p.email,
                    adulto_nombre=s.adulto_nombre, adulto_telefono=s.adulto_telefono,
                    fecha_ingreso=s.fecha_ingreso, modalidad_seguro=s.modalidad_seguro, activo=s.activo,
                    categoria=s.categoria, arancel=s.arancel)


def cargo_out(c: Cargo) -> CargoOut:
    return CargoOut(id=c.id, periodo=c.periodo, detalle=c.detalle, tipo=c.producto.tipo.value,
                    monto_total=c.monto_total, monto_aplicado=c.monto_aplicado, saldo=c.saldo, estado=c.estado,
                    fecha_generacion=c.fecha_generacion, motivo_anulacion=c.motivo_anulacion, arancel_id=c.arancel_id)


@router.get("", response_model=list[SocioResumen])
def buscar(q: str = "", activos: bool = True, con_deuda: bool = False, categoria_id: int | None = None,
           limite: int | None = Query(None, ge=1), orden: str = Query("apellido", pattern="^(apellido|categoria|numero)$"),
           db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return svc.buscar(db, q, activos, con_deuda, categoria_id, limite, orden)


@router.post("", response_model=SocioOut, status_code=201)
def crear(datos: SocioCrear, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*COBRADORES))):
    return socio_out(svc.crear(db, datos))


@router.get("/{socio_id}", response_model=SocioOut)
def obtener(socio_id: int, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return socio_out(svc.obtener(db, socio_id))


@router.put("/{socio_id}", response_model=SocioOut)
def actualizar(socio_id: int, datos: SocioActualizar, db: Session = Depends(get_db),
               usuario: Usuario = Depends(requiere(*COBRADORES))):
    return socio_out(svc.actualizar(db, socio_id, datos, usuario))


@router.delete("/{socio_id}", response_model=SocioOut)
def dar_de_baja(socio_id: int, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*COBRADORES))):
    return socio_out(svc.dar_de_baja(db, socio_id))


@router.post("/{socio_id}/reactivar", response_model=SocioOut)
def reactivar(socio_id: int, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*COBRADORES))):
    return socio_out(svc.reactivar(db, socio_id))


@router.get("/{socio_id}/estado-cuenta", response_model=EstadoCuentaOut)
def estado_cuenta(socio_id: int, anio: int | None = None, db: Session = Depends(get_db),
                  _: Usuario = Depends(requiere(*TODOS))):
    e = svc.estado_cuenta(db, socio_id, anio)
    return EstadoCuentaOut(socio=socio_out(e["socio"]), anio=e["anio"], temporada=e["temporada"],
                           deuda=e["deuda"], seguro_pagadas=e["seguro_pagadas"], seguro_cuotas=e["seguro_cuotas"], pendientes=[cargo_out(c) for c in e["pendientes"]],
                           cargos=[cargo_out(c) for c in e["cargos"]], cobros=e["cobros"])
