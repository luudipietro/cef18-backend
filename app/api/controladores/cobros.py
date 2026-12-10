"""Controlador de cobros, comprobantes e historial de cobros."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.infraestructura.db import get_db
from app.api.dependencias import COBRADORES, TODOS, requiere
from app.dominio import EstadoCobro, Usuario
from app.api.esquemas.cobros import AnularIn, CambioFechaIn, CobroIn, CobroResumen, ComprobanteOut
from app.aplicacion import cobros as svc

router = APIRouter(prefix="/cobros", tags=["Cobros"])


@router.get("", response_model=list[CobroResumen])
def listar(desde: date | None = None, hasta: date | None = None, q: str = "", estado: EstadoCobro | None = None,
           limite: int = Query(500, ge=1, le=2000), db: Session = Depends(get_db),
           _: Usuario = Depends(requiere(*TODOS))):
    """Historial de cobros por fecha (del club), socio o Nº de comprobante; los más nuevos primero."""
    return svc.listar(db, desde, hasta, q, estado, limite)


@router.post("", response_model=ComprobanteOut, status_code=201)
def registrar(datos: CobroIn, db: Session = Depends(get_db), usuario: Usuario = Depends(requiere(*COBRADORES))):
    cobro = svc.registrar_cobro(db, datos, usuario)
    return svc.comprobante(db, cobro.id)


@router.get("/{cobro_id}/comprobante", response_model=ComprobanteOut)
def comprobante(cobro_id: int, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return svc.comprobante(db, cobro_id)


@router.post("/{cobro_id}/anular", response_model=ComprobanteOut)
def anular(cobro_id: int, datos: AnularIn, db: Session = Depends(get_db),
           usuario: Usuario = Depends(requiere(*COBRADORES))):
    """Anula un cobro registrado por error: los cargos vuelven a quedar pendientes."""
    svc.anular_cobro(db, cobro_id, datos.motivo, usuario)
    return svc.comprobante(db, cobro_id)


@router.post("/{cobro_id}/fecha", response_model=ComprobanteOut)
def cambiar_fecha(cobro_id: int, datos: CambioFechaIn, db: Session = Depends(get_db),
                  usuario: Usuario = Depends(requiere(*COBRADORES))):
    """Corrige la fecha de un cobro (mal cargado o registrado otro día): queda quién, cuándo y por qué."""
    svc.cambiar_fecha(db, cobro_id, datos, usuario)
    return svc.comprobante(db, cobro_id)
