"""Controlador de cobros y comprobantes."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.infraestructura.db import get_db
from app.api.dependencias import COBRADORES, requiere
from app.dominio import Usuario
from app.api.esquemas.cobros import AnularIn, CobroIn, ComprobanteOut
from app.aplicacion import cobros as svc

router = APIRouter(prefix="/cobros", tags=["Cobros"])


@router.post("", response_model=ComprobanteOut, status_code=201)
def registrar(datos: CobroIn, db: Session = Depends(get_db), usuario: Usuario = Depends(requiere(*COBRADORES))):
    cobro = svc.registrar_cobro(db, datos, usuario)
    return svc.comprobante(db, cobro.id)


@router.get("/{cobro_id}/comprobante", response_model=ComprobanteOut)
def comprobante(cobro_id: int, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*COBRADORES))):
    return svc.comprobante(db, cobro_id)


@router.post("/{cobro_id}/anular", response_model=ComprobanteOut)
def anular(cobro_id: int, datos: AnularIn, db: Session = Depends(get_db),
           usuario: Usuario = Depends(requiere(*COBRADORES))):
    """Anula un cobro registrado por error: los cargos vuelven a quedar pendientes."""
    svc.anular_cobro(db, cobro_id, datos.motivo, usuario)
    return svc.comprobante(db, cobro_id)
