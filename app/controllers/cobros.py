"""Controlador de cobros y comprobantes."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import COBRADORES, requiere
from app.models import Usuario
from app.schemas.cobros import CobroIn, ComprobanteOut
from app.services import cobros as svc

router = APIRouter(prefix="/cobros", tags=["Cobros"])


@router.post("", response_model=ComprobanteOut, status_code=201)
def registrar(datos: CobroIn, db: Session = Depends(get_db), usuario: Usuario = Depends(requiere(*COBRADORES))):
    cobro = svc.registrar_cobro(db, datos, usuario)
    return svc.comprobante(db, cobro.id)


@router.get("/{cobro_id}/comprobante", response_model=ComprobanteOut)
def comprobante(cobro_id: int, db: Session = Depends(get_db), _: Usuario = Depends(requiere(*COBRADORES))):
    return svc.comprobante(db, cobro_id)
