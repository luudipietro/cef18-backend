"""Controlador de la liquidación del pago a profesores (encargado de pagos y administrador)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencias import requiere
from app.api.esquemas.cobros import AnularIn
from app.api.esquemas.liquidaciones import CuotaLiquidada, LiquidacionGenerar, LiquidacionOut, LiquidacionResumen
from app.aplicacion import liquidaciones as svc
from app.dominio import Liquidacion, Rol, Usuario
from app.infraestructura.db import get_db

router = APIRouter(prefix="/liquidaciones", tags=["Liquidaciones"])
liquidadores = requiere(Rol.ENCARGADO_PAGOS, Rol.ADMIN)


def _nombre(u) -> str | None:
    return u.persona.nombre_completo if u is not None else None


def resumen(liq: Liquidacion) -> dict:
    return {"id": liq.id, "periodo": f"{liq.periodo:%Y-%m}", "fecha_desde": liq.fecha_desde,
            "fecha_hasta": liq.fecha_hasta, "estado": liq.estado, "total": liq.total,
            "cantidad_cuotas": sum(d.cantidad_cuotas for d in liq.detalles),
            "generada_por": _nombre(liq.generador), "fecha_generacion": liq.fecha_generacion,
            "cerrada_por": _nombre(liq.cerrador), "fecha_cierre": liq.fecha_cierre}


def liquidacion_out(db: Session, liq: Liquidacion) -> LiquidacionOut:
    return LiquidacionOut(**resumen(liq), **svc.detalle(db, liq), motivo_anulacion=liq.motivo_anulacion,
                          anulada_por=_nombre(liq.anulador), fecha_anulacion=liq.fecha_anulacion)


@router.get("", response_model=list[LiquidacionResumen])
def listar(db: Session = Depends(get_db), _: Usuario = Depends(liquidadores)):
    return [resumen(l) for l in svc.listar(db)]


@router.post("", response_model=LiquidacionOut, status_code=201)
def generar(datos: LiquidacionGenerar, db: Session = Depends(get_db), usuario: Usuario = Depends(liquidadores)):
    """Genera el borrador del período: se puede recalcular hasta cerrarlo."""
    return liquidacion_out(db, svc.generar_borrador(db, datos, usuario))


@router.get("/{liquidacion_id}", response_model=LiquidacionOut)
def obtener(liquidacion_id: int, db: Session = Depends(get_db), _: Usuario = Depends(liquidadores)):
    return liquidacion_out(db, svc.obtener(db, liquidacion_id))


@router.get("/{liquidacion_id}/cuotas", response_model=list[CuotaLiquidada])
def cuotas(liquidacion_id: int, db: Session = Depends(get_db), _: Usuario = Depends(liquidadores)):
    return svc.cuotas_de(db, svc.obtener(db, liquidacion_id))


@router.post("/{liquidacion_id}/recalcular", response_model=LiquidacionOut)
def recalcular(liquidacion_id: int, db: Session = Depends(get_db), _: Usuario = Depends(liquidadores)):
    return liquidacion_out(db, svc.recalcular(db, liquidacion_id))


@router.post("/{liquidacion_id}/cerrar", response_model=LiquidacionOut)
def cerrar(liquidacion_id: int, db: Session = Depends(get_db), usuario: Usuario = Depends(liquidadores)):
    return liquidacion_out(db, svc.cerrar(db, liquidacion_id, usuario))


@router.post("/{liquidacion_id}/anular", response_model=LiquidacionOut)
def anular(liquidacion_id: int, datos: AnularIn, db: Session = Depends(get_db),
           usuario: Usuario = Depends(liquidadores)):
    return liquidacion_out(db, svc.anular(db, liquidacion_id, datos.motivo, usuario))
