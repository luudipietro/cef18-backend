"""Casos de uso de los MONTOS (solo el administrador): cuota social por arancel, monto por cuota para los
profesores y precio del seguro.

Al cambiar el monto de una cuota o del seguro, los cargos PENDIENTES (sin ningún pago) se anulan y se regeneran
con el monto nuevo; los PARCIALES y PAGADOS no se tocan (igual criterio que el cambio de arancel, regla 9).
El monto por cuota del profesor se toma al calcular cada liquidación: las cerradas no cambian.
"""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aplicacion import cargos as svc_cargos
from app.aplicacion.dto import ArancelDatos, SeguroDatos
from app.dominio import (Arancel, Cargo, EstadoCargo, ModalidadSeguro, Producto, Socio, TipoProducto, Usuario)
from app.dominio.errores import NoEncontradoError, ReglaNegocioError


def _pesos(v: Decimal) -> str:
    """45000 → «$ 45.000»; 1234.5 → «$ 1.234,50»."""
    return "$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".").removesuffix(",00")


def _cuotas_pendientes(db: Session, arancel_id: int | None = None) -> list[Cargo]:
    q = (select(Cargo).join(Producto, Producto.id == Cargo.producto_id)
         .where(Producto.tipo == TipoProducto.CUOTA, Cargo.estado == EstadoCargo.PENDIENTE))
    if arancel_id is not None:
        q = q.where(Cargo.arancel_id == arancel_id)
    return list(db.scalars(q.order_by(Cargo.socio_id, Cargo.periodo)).unique())


def _seguros_pendientes(db: Session, producto_id: int) -> list[Cargo]:
    return list(db.scalars(select(Cargo).where(Cargo.producto_id == producto_id,
                                               Cargo.estado == EstadoCargo.PENDIENTE)
                           .order_by(Cargo.socio_id, Cargo.id)).unique())


def seguro_actual(db: Session) -> Producto:
    return svc_cargos.producto_activo(db, TipoProducto.SEGURO)


def resumen(db: Session) -> dict:
    """Aranceles (también los inactivos) y seguro, con cuántos cargos pendientes cambiarían."""
    socios = dict(db.execute(select(Socio.arancel_id, func.count()).where(Socio.activo)
                             .group_by(Socio.arancel_id)).all())
    pendientes: dict[int, int] = {}
    for c in _cuotas_pendientes(db):
        pendientes[c.arancel_id] = pendientes.get(c.arancel_id, 0) + 1
    aranceles = [{"id": a.id, "nombre": a.nombre, "monto": a.monto, "monto_profesor": a.monto_profesor,
                  "activo": a.activo, "socios_activos": socios.get(a.id, 0),
                  "cuotas_pendientes": pendientes.get(a.id, 0)}
                 for a in db.scalars(select(Arancel).order_by(Arancel.activo.desc(), Arancel.monto.desc()))]
    seguro = seguro_actual(db)
    return {"aranceles": aranceles,
            "seguro": {"id": seguro.id, "nombre": seguro.nombre, "precio_base": seguro.precio_base,
                       "permite_cuotas": seguro.permite_cuotas, "cantidad_cuotas": seguro.cantidad_cuotas,
                       "precio_cuota": seguro.precio_cuota,
                       "cargos_pendientes": len(_seguros_pendientes(db, seguro.id))}}


def _validar_nombre(db: Session, nombre: str, arancel_id: int | None = None) -> None:
    otro = db.scalar(select(Arancel).where(func.lower(Arancel.nombre) == nombre.lower()))
    if otro is not None and otro.id != arancel_id:
        raise ReglaNegocioError(f"Ya existe un arancel llamado «{otro.nombre}»", 409)


def crear_arancel(db: Session, datos: ArancelDatos) -> Arancel:
    _validar_nombre(db, datos.nombre)
    arancel = Arancel(nombre=datos.nombre, monto=datos.monto, monto_profesor=datos.monto_profesor,
                      activo=datos.activo)
    db.add(arancel)
    db.commit()
    db.refresh(arancel)
    return arancel


def actualizar_arancel(db: Session, arancel_id: int, datos: ArancelDatos, usuario: Usuario) -> int:
    """Devuelve cuántas cuotas pendientes se regeneraron con el monto nuevo."""
    arancel = db.get(Arancel, arancel_id)
    if arancel is None:
        raise NoEncontradoError("Arancel inexistente")
    _validar_nombre(db, datos.nombre, arancel.id)
    if not datos.activo and arancel.activo:
        activos = db.scalar(select(func.count()).select_from(Socio)
                            .where(Socio.activo, Socio.arancel_id == arancel.id))
        if activos:
            raise ReglaNegocioError(f"No se puede desactivar: {activos} socio{'s' if activos > 1 else ''} "
                                    f"activo{'s' if activos > 1 else ''} tiene{'n' if activos > 1 else ''} este "
                                    "arancel. Primero cambiales el arancel.", 409)
    regeneradas = 0
    if datos.monto != arancel.monto:
        motivo = f"Cambio del monto de la cuota {arancel.nombre}: {_pesos(arancel.monto)} → {_pesos(datos.monto)}"
        for c in _cuotas_pendientes(db, arancel.id):
            svc_cargos.regenerar_con_monto(db, c, datos.monto, motivo, usuario)
            regeneradas += 1
    arancel.nombre = datos.nombre
    arancel.monto = datos.monto
    arancel.monto_profesor = datos.monto_profesor
    arancel.activo = datos.activo
    db.commit()
    return regeneradas


def actualizar_seguro(db: Session, datos: SeguroDatos, usuario: Usuario) -> int:
    """Devuelve cuántos cargos pendientes del seguro se regeneraron con el precio nuevo."""
    seguro = seguro_actual(db)
    en_cuotas = seguro.permite_cuotas and seguro.cantidad_cuotas > 1
    if en_cuotas and datos.precio_cuota is None:
        raise ReglaNegocioError("Falta el precio de cada cuota del seguro")
    precio_cuota = datos.precio_cuota if en_cuotas else seguro.precio_cuota
    regenerados = 0
    for c in _seguros_pendientes(db, seguro.id):
        cuota = en_cuotas and db.get(Socio, c.socio_id).modalidad_seguro == ModalidadSeguro.CUOTAS
        nuevo = precio_cuota if cuota else datos.precio_base
        if nuevo != c.monto_total:
            svc_cargos.regenerar_con_monto(
                db, c, nuevo, f"Cambio del precio del seguro: {_pesos(c.monto_total)} → {_pesos(nuevo)}", usuario)
            regenerados += 1
    seguro.precio_base = datos.precio_base
    seguro.precio_cuota = precio_cuota
    db.commit()
    return regenerados
