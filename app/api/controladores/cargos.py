"""Controlador de cargos: generación mensual, cuotas adelantadas y anulación."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.controladores.socios import cargo_out
from app.infraestructura.db import get_db
from app.api.dependencias import COBRADORES, requiere
from app.dominio import Rol, Usuario
from app.api.esquemas.cobros import AnularIn, CuotaAdelantadaIn, GenerarMensualIn, GenerarMensualOut
from app.api.esquemas.socios import CargoOut
from app.aplicacion import cargos as svc
from app.aplicacion import socios as svc_socios

router = APIRouter(prefix="/cargos", tags=["Cargos"])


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


@router.post("/{cargo_id}/anular", response_model=CargoOut)
def anular(cargo_id: int, datos: AnularIn, db: Session = Depends(get_db),
           usuario: Usuario = Depends(requiere(*COBRADORES))):
    return cargo_out(svc.anular_cargo(db, cargo_id, datos.motivo, usuario))
