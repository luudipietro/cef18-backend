"""Controlador de montos (solo el administrador): cuotas por arancel, monto por cuota del profesor y seguro."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencias import requiere
from app.api.esquemas.montos import ArancelDatos, CambioMontoOut, MontosOut, SeguroDatos
from app.aplicacion import montos as svc
from app.dominio import Rol, Usuario
from app.infraestructura.db import get_db

router = APIRouter(prefix="/montos", tags=["Montos"])
admin = requiere(Rol.ADMIN)


@router.get("", response_model=MontosOut)
def resumen(db: Session = Depends(get_db), _: Usuario = Depends(admin)):
    return svc.resumen(db)


@router.post("/aranceles", response_model=MontosOut, status_code=201)
def crear_arancel(datos: ArancelDatos, db: Session = Depends(get_db), _: Usuario = Depends(admin)):
    svc.crear_arancel(db, datos)
    return svc.resumen(db)


@router.put("/aranceles/{arancel_id}", response_model=CambioMontoOut)
def actualizar_arancel(arancel_id: int, datos: ArancelDatos, db: Session = Depends(get_db),
                       usuario: Usuario = Depends(admin)):
    """Si cambia el monto de la cuota, las cuotas PENDIENTES de ese arancel se regeneran con el monto nuevo."""
    return {"regenerados": svc.actualizar_arancel(db, arancel_id, datos, usuario)}


@router.put("/seguro", response_model=CambioMontoOut)
def actualizar_seguro(datos: SeguroDatos, db: Session = Depends(get_db), usuario: Usuario = Depends(admin)):
    """Los cargos PENDIENTES del seguro se regeneran con el precio nuevo."""
    return {"regenerados": svc.actualizar_seguro(db, datos, usuario)}
