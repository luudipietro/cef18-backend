"""Reglas de negocio de los CARGOS (deudas): generación al alta, cuotas mensuales y anulación."""
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errores import NoEncontradoError, ReglaNegocioError
from app.models import Cargo, EstadoCargo, ModalidadSeguro, Producto, Socio, TipoProducto, Usuario

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]


def periodo_de(fecha: date) -> str:
    return f"{fecha.year}-{fecha.month:02d}"


def nombre_periodo(periodo: str) -> str:
    anio, mes = periodo.split("-")
    return f"{MESES[int(mes) - 1]} {anio}"


def producto_activo(db: Session, tipo: TipoProducto) -> Producto:
    prod = db.scalars(select(Producto).where(Producto.tipo == tipo, Producto.activo)
                      .order_by(Producto.id)).first()
    if prod is None:
        raise ReglaNegocioError(f"No hay un producto activo de tipo {tipo.value} en el catálogo")
    return prod


def generar_cuota(db: Session, socio: Socio, periodo: str) -> tuple[Cargo, bool]:
    """Genera la cuota social del período (mensual o adelantada). Nunca duplica.

    Devuelve (cargo, creado). El monto surge del arancel del socio (montos fijos).
    Con arancel de monto 0 (beca) el cargo nace PAGADO: no hay nada que cobrar.
    """
    prod = producto_activo(db, TipoProducto.CUOTA)
    existente = db.scalar(select(Cargo).where(Cargo.socio_id == socio.id, Cargo.producto_id == prod.id,
                                              Cargo.periodo == periodo))
    if existente is not None:
        return existente, False
    monto = socio.arancel.monto
    cargo = Cargo(socio_id=socio.id, producto_id=prod.id, periodo=periodo,
                  detalle=f"Cuota social · {nombre_periodo(periodo)}", monto_total=monto,
                  estado=EstadoCargo.PAGADO if monto == 0 else EstadoCargo.PENDIENTE)
    db.add(cargo)
    db.flush()
    return cargo, True


def generar_cargos_alta(db: Session, socio: Socio) -> list[Cargo]:
    """RN-01: al alta se generan matrícula, seguro (único o en cuotas) y la cuota del mes de ingreso."""
    cargos: list[Cargo] = []
    matricula = producto_activo(db, TipoProducto.MATRICULA)
    cargos.append(Cargo(socio_id=socio.id, producto_id=matricula.id, detalle=matricula.nombre,
                        monto_total=matricula.precio_base))
    seguro = producto_activo(db, TipoProducto.SEGURO)
    if socio.modalidad_seguro == ModalidadSeguro.CUOTAS and seguro.permite_cuotas and seguro.cantidad_cuotas > 1:
        monto_cuota = seguro.precio_cuota or (seguro.precio_base / seguro.cantidad_cuotas).quantize(Decimal("0.01"))
        for i in range(1, seguro.cantidad_cuotas + 1):
            cargos.append(Cargo(socio_id=socio.id, producto_id=seguro.id,
                                detalle=f"{seguro.nombre} · cuota {i}/{seguro.cantidad_cuotas}",
                                monto_total=monto_cuota))
    else:
        cargos.append(Cargo(socio_id=socio.id, producto_id=seguro.id, detalle=f"{seguro.nombre} · pago único",
                            monto_total=seguro.precio_base))
    db.add_all(cargos)
    db.flush()
    cuota, _ = generar_cuota(db, socio, periodo_de(socio.fecha_ingreso))
    cargos.append(cuota)
    return cargos


def generar_cuotas_mensuales(db: Session, periodo: str) -> tuple[int, int]:
    """Genera la cuota del período para todos los socios activos. Devuelve (creadas, ya existentes)."""
    creadas = existentes = 0
    for socio in db.scalars(select(Socio).where(Socio.activo)).unique():
        _, creado = generar_cuota(db, socio, periodo)
        creadas += creado
        existentes += not creado
    db.commit()
    return creadas, existentes


def generar_cargo_producto(db: Session, socio: Socio, producto_id: int) -> Cargo:
    """Cargo puntual de un producto del catálogo (torneo, viaje, otro)."""
    prod = db.get(Producto, producto_id)
    if prod is None or not prod.activo:
        raise NoEncontradoError("Producto inexistente")
    if prod.tipo == TipoProducto.CUOTA:
        raise ReglaNegocioError("Las cuotas sociales se generan por período")
    cargo = Cargo(socio_id=socio.id, producto_id=prod.id, detalle=prod.nombre, monto_total=prod.precio_base)
    db.add(cargo)
    db.commit()
    return cargo


def anular_cargo(db: Session, cargo_id: int, motivo: str, usuario: Usuario) -> Cargo:
    """RN-05: la anulación nunca borra el registro; deja motivo, fecha y responsable.

    Solo se anulan cargos PENDIENTES: uno con pagos aplicados requeriría una devolución.
    """
    cargo = db.get(Cargo, cargo_id)
    if cargo is None:
        raise NoEncontradoError("Cargo inexistente")
    if cargo.estado != EstadoCargo.PENDIENTE:
        raise ReglaNegocioError(f"No se puede anular un cargo en estado {cargo.estado.value}", 409)
    cargo.estado = EstadoCargo.ANULADO
    cargo.motivo_anulacion = motivo.strip()
    cargo.fecha_anulacion = datetime.now(UTC)
    cargo.anulado_por = usuario.id
    db.commit()
    return cargo
