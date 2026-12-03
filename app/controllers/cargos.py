"""Controlador de cargos: generación mensual, cuotas adelantadas, cargos puntuales y anulación."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.controllers.socios import cargo_out
from app.core.db import get_db
from app.core.deps import COBRADORES, requiere
from app.models import Rol, Usuario
from app.schemas.cobros import AnularIn, CuotaAdelantadaIn, GenerarMensualIn, GenerarMensualOut
from app.schemas.socios import CargoOut
from app.services import cargos as svc
from app.services import socios as svc_socios

router = APIRouter(prefix="/cargos", tags=["Cargos"])


class CargoProductoIn(BaseModel):
    socio_id: int
    producto_id: int


@router.post("/generar-mensual", response_model=GenerarMensualOut)
def generar_mensual(datos: GenerarMensualIn, db: Session = Depends(get_db),
                    _: Usuario = Depends(requiere(Rol.ADMIN))):
    creadas, existentes = svc.generar_cuotas_mensuales(db, datos.periodo)
    return GenerarMensualOut(periodo=datos.periodo, generados=creadas, ya_existentes=existentes)


@router.post("/cuota-adelantada", response_model=CargoOut)
def cuota_adelantada(datos: CuotaAdelantadaIn, db: Session = Depends(get_db),
                     _: Usuario = Depends(requiere(*COBRADORES))):
    socio = svc_socios.obtener(db, datos.socio_id)
    cargo, _creado = svc.generar_cuota(db, socio, datos.periodo)
    db.commit()
    return cargo_out(cargo)


@router.post("/producto", response_model=CargoOut, status_code=201)
def cargo_producto(datos: CargoProductoIn, db: Session = Depends(get_db),
                   _: Usuario = Depends(requiere(*COBRADORES))):
    socio = svc_socios.obtener(db, datos.socio_id)
    return cargo_out(svc.generar_cargo_producto(db, socio, datos.producto_id))


@router.post("/{cargo_id}/anular", response_model=CargoOut)
def anular(cargo_id: int, datos: AnularIn, db: Session = Depends(get_db),
           usuario: Usuario = Depends(requiere(Rol.ADMIN))):
    return cargo_out(svc.anular_cargo(db, cargo_id, datos.motivo, usuario))
