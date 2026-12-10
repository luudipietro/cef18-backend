"""Controlador de catálogos (lectura) y de usuarios autorizantes de descuentos."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infraestructura.db import get_db
from app.api.dependencias import COBRADORES, TODOS, requiere
from app.infraestructura.config import get_settings
from app.dominio import Arancel, Categoria, MetodoPago, Producto, Rol, Usuario
from app.api.esquemas.catalogos import ArancelOut, CategoriaOut, MetodoPagoOut, ProductoOut
from app.api.esquemas.cobros import AutorizanteOut

router = APIRouter(tags=["Catálogos"])


@router.get("/categorias", response_model=list[CategoriaOut])
def categorias(db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return db.scalars(select(Categoria).order_by(Categoria.anio_referencia.desc())).all()


@router.get("/aranceles", response_model=list[ArancelOut])
def aranceles(db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return db.scalars(select(Arancel).where(Arancel.activo).order_by(Arancel.monto.desc())).all()


@router.get("/productos", response_model=list[ProductoOut])
def productos(db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return db.scalars(select(Producto).where(Producto.activo).order_by(Producto.tipo, Producto.nombre)).all()


@router.get("/metodos-pago", response_model=list[MetodoPagoOut])
def metodos_pago(db: Session = Depends(get_db), _: Usuario = Depends(requiere(*TODOS))):
    return db.scalars(select(MetodoPago).where(MetodoPago.activo).order_by(MetodoPago.id)).all()


@router.get("/usuarios/autorizantes", response_model=list[AutorizanteOut])
def autorizantes(db: Session = Depends(get_db), _: Usuario = Depends(requiere(*COBRADORES))):
    """Administradores que pueden autorizar descuentos."""
    admins = db.scalars(select(Usuario).where(Usuario.rol == Rol.ADMIN, Usuario.activo)).unique()
    return [AutorizanteOut(id=u.id, nombre=u.persona.nombre_completo) for u in admins]


@router.get("/configuracion")
def configuracion(_: Usuario = Depends(requiere(*TODOS))):
    """Reglas configurables que la Vista necesita conocer."""
    s = get_settings()
    return {"seguro_antes_que_cuota": s.seguro_antes_que_cuota, "caja_exige_apertura": get_settings().caja_exige_apertura, "cuotas_en_orden": s.cuotas_en_orden}
