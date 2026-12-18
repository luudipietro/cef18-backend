"""Controlador del módulo de reportes.

Los de socios (seguros para la aseguradora, deudores y planilla por categoría) los ven todos los roles; los que
muestran la plata del club (cuotas e ingresos por período, liquidaciones y caja), el encargado y el administrador.
"""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencias import TODOS, requiere
from app.api.esquemas.reportes import (CuotasPorPeriodoOut, DeudoresOut, DiaCaja, EgresoReporte,
                                       HistoricoLiquidacionesOut, IngresosOut, PeriodoOut, SeguroAsegurado,
                                       SocioPlanilla)
from app.aplicacion import reportes as svc
from app.dominio import ConceptoEgreso, Rol, Usuario
from app.infraestructura.db import get_db

router = APIRouter(prefix="/reportes", tags=["Reportes"])
todos = requiere(*TODOS)
finanzas = requiere(Rol.ENCARGADO_PAGOS, Rol.ADMIN)
AGRUPAR = Query("cierre", pattern="^(cierre|mes|total)$",
                description="cierre: períodos de cierre de liquidación · mes: meses calendario · total: todo el rango")


@router.get("/periodos", response_model=list[PeriodoOut])
def periodos(db: Session = Depends(get_db), _: Usuario = Depends(finanzas)):
    """Períodos de cierre: del día siguiente a un cierre de liquidación hasta el próximo; el último, hasta hoy."""
    return [svc._periodo_out(p) for p in svc.periodos_de_cierre(db)]


@router.get("/seguros", response_model=list[SeguroAsegurado])
def seguros(desde: date, hasta: date, db: Session = Depends(get_db), _: Usuario = Depends(todos)):
    """Socios asegurados entre dos fechas, para informar a la aseguradora (RF-14)."""
    return svc.seguros(db, desde, hasta)


@router.get("/deudores", response_model=DeudoresOut)
def deudores(categoria_id: int | None = None, minimo_cuotas: int = Query(0, ge=0, le=12),
             db: Session = Depends(get_db), _: Usuario = Depends(todos)):
    return svc.deudores(db, categoria_id, minimo_cuotas)


@router.get("/planilla-categorias", response_model=list[SocioPlanilla])
def planilla_categorias(categoria_id: int | None = None, anio: int | None = Query(None, ge=2020, le=2100),
                        db: Session = Depends(get_db), _: Usuario = Depends(todos)):
    return svc.planilla_categorias(db, categoria_id, anio)


@router.get("/cuotas", response_model=CuotasPorPeriodoOut)
def cuotas(desde: date, hasta: date, agrupar: str = AGRUPAR, db: Session = Depends(get_db),
           _: Usuario = Depends(finanzas)):
    return svc.cuotas_por_periodo(db, desde, hasta, agrupar)


@router.get("/liquidaciones", response_model=HistoricoLiquidacionesOut)
def liquidaciones(desde: date, hasta: date, db: Session = Depends(get_db), _: Usuario = Depends(finanzas)):
    """Liquidaciones cerradas cuyo día de cierre cae entre las dos fechas."""
    return svc.historico_liquidaciones(db, desde, hasta)


@router.get("/caja", response_model=list[DiaCaja])
def caja(desde: date, hasta: date, db: Session = Depends(get_db), _: Usuario = Depends(finanzas)):
    return svc.resumen_caja(db, desde, hasta)


@router.get("/egresos", response_model=list[EgresoReporte])
def egresos(desde: date, hasta: date, concepto: ConceptoEgreso | None = None, incluir_anulados: bool = False,
            db: Session = Depends(get_db), _: Usuario = Depends(finanzas)):
    return svc.egresos(db, desde, hasta, concepto, incluir_anulados)


@router.get("/ingresos", response_model=IngresosOut)
def ingresos(desde: date, hasta: date, agrupar: str = AGRUPAR, db: Session = Depends(get_db),
             _: Usuario = Depends(finanzas)):
    return svc.ingresos_por_periodo(db, desde, hasta, agrupar)
