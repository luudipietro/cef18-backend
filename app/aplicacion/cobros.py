"""Casos de uso de los COBROS: aplicación de pagos a cargos, descuentos, métodos de pago y anulación."""
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infraestructura.config import get_settings
from app.dominio.errores import NoEncontradoError, ReglaNegocioError
from app.dominio import (Cargo, Cobro, CobroCargo, CobroMetodoPago, EstadoCargo, EstadoCobro, Liquidacion, MetodoPago,
                        Producto, Rol, Socio, TipoProducto, Usuario)
from app.aplicacion.dto import CobroIn
from app.aplicacion.numeros_letras import numero_a_letras

CENT = Decimal("0.01")


def _redondear(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def registrar_cobro(db: Session, datos: CobroIn, usuario: Usuario) -> Cobro:
    socio = db.get(Socio, datos.socio_id)
    if socio is None:
        raise NoEncontradoError("Socio inexistente")

    ids = [linea.cargo_id for linea in datos.lineas]
    if len(ids) != len(set(ids)):
        raise ReglaNegocioError("Un mismo cargo no puede aparecer dos veces en el cobro")
    # Bloqueo de las filas para evitar dos cobros simultáneos del mismo cargo
    cargos = {c.id: c for c in db.scalars(select(Cargo).where(Cargo.id.in_(ids)).with_for_update(of=Cargo)).unique()}

    cobro = Cobro(socio_id=socio.id, usuario_id=usuario.id, monto_total=Decimal(0),
                  observaciones=datos.observaciones)
    total = Decimal(0)
    for linea in datos.lineas:
        cargo = cargos.get(linea.cargo_id)
        if cargo is None or cargo.socio_id != socio.id:
            raise ReglaNegocioError(f"El cargo {linea.cargo_id} no pertenece al socio")
        if cargo.estado not in (EstadoCargo.PENDIENTE, EstadoCargo.PARCIAL):
            raise ReglaNegocioError(f"«{cargo.detalle}» está {cargo.estado.value} y no admite cobros", 409)
        saldo = cargo.saldo
        nominal = _redondear(linea.monto_nominal if linea.monto_nominal is not None else saldo)
        if nominal > saldo:
            raise ReglaNegocioError(f"«{cargo.detalle}»: el monto ({nominal}) supera el saldo ({saldo})")

        autorizante = None
        if linea.descuento_pct > 0:
            # RN-06: el descuento queda registrado con su motivo y quién lo autorizó (un administrador)
            if not (linea.motivo_descuento or "").strip():
                raise ReglaNegocioError("Todo descuento requiere un motivo")
            autorizante = db.get(Usuario, linea.autorizado_por) if linea.autorizado_por else None
            if autorizante is None or not autorizante.activo or autorizante.rol != Rol.ADMIN:
                raise ReglaNegocioError("El descuento debe estar autorizado por un administrador")
        cobrado = _redondear(nominal * (Decimal(100) - linea.descuento_pct) / Decimal(100))
        cobro.lineas.append(CobroCargo(
            cargo_id=cargo.id, monto_nominal=nominal, descuento_pct=linea.descuento_pct,
            motivo_descuento=(linea.motivo_descuento or "").strip() or None,
            autorizado_por=autorizante.id if autorizante else None, monto_cobrado=cobrado))
        total += cobrado

    _validar_seguro_antes_que_cuota(db, socio, cargos, datos)

    metodos = {m.id: m for m in db.scalars(select(MetodoPago)).all()}
    suma_pagos = Decimal(0)
    for pago in datos.pagos:
        metodo = metodos.get(pago.metodo_pago_id)
        if metodo is None or not metodo.activo:
            raise ReglaNegocioError("Método de pago inexistente o inactivo")
        monto = _redondear(pago.monto)
        suma_pagos += monto
        cobro.pagos.append(CobroMetodoPago(metodo_pago_id=metodo.id, monto=monto))
    if suma_pagos != total:
        raise ReglaNegocioError(f"La suma de los métodos de pago ({suma_pagos}) no coincide con el total ({total})")

    cobro.monto_total = total
    db.add(cobro)
    db.flush()
    # Actualizar el estado de cada cargo según lo aplicado
    for linea in cobro.lineas:
        _recalcular_estado(db, cargos[linea.cargo_id])
    db.commit()
    db.refresh(cobro)
    return cobro


def _validar_seguro_antes_que_cuota(db: Session, socio: Socio, cargos: dict[int, Cargo], datos: CobroIn) -> None:
    """RN-11: no se cobra la cuota social sin el seguro pagado.

    Si el seguro se paga en cuotas, alcanza con la primera. Cuenta como pagada si ya lo estaba o si se
    cancela completa en este mismo cobro.
    """
    if not get_settings().seguro_antes_que_cuota:
        return
    if not any(c.producto.tipo == TipoProducto.CUOTA for c in cargos.values()):
        return
    primer_seguro = db.scalars(select(Cargo).join(Producto, Producto.id == Cargo.producto_id).where(
        Cargo.socio_id == socio.id, Producto.tipo == TipoProducto.SEGURO, Cargo.estado != EstadoCargo.ANULADO)
        .order_by(Cargo.id)).first()
    if primer_seguro is None or primer_seguro.estado == EstadoCargo.PAGADO:
        return
    linea = next((x for x in datos.lineas if x.cargo_id == primer_seguro.id), None)
    if linea is None or (linea.monto_nominal is not None and linea.monto_nominal < primer_seguro.saldo):
        raise ReglaNegocioError("No se puede cobrar la cuota social sin el seguro pagado "
                                f"(falta «{primer_seguro.detalle}»)")


def _recalcular_estado(db: Session, cargo: Cargo) -> None:
    """Estado del cargo según lo aplicado por los cobros vigentes."""
    db.refresh(cargo, attribute_names=["aplicaciones"])
    aplicado = cargo.monto_aplicado
    if aplicado >= cargo.monto_total:
        cargo.estado = EstadoCargo.PAGADO
    elif aplicado > 0:
        cargo.estado = EstadoCargo.PARCIAL
    else:
        cargo.estado = EstadoCargo.PENDIENTE


def anular_cobro(db: Session, cobro_id: int, motivo: str, usuario: Usuario) -> Cobro:
    """Anula un cobro registrado por error. No se borra: queda con motivo, fecha y responsable.

    Los cargos que cancelaba vuelven a quedar pendientes (o parciales, si tienen otros pagos), y el cobro
    deja de contar para la liquidación a profesores y para la caja.
    """
    cobro = obtener(db, cobro_id)
    if cobro.estado == EstadoCobro.ANULADO:
        raise ReglaNegocioError("El cobro ya está anulado", 409)
    # Regla 10: lo que ya se liquidó a los profesores no puede dejar de estar cobrado.
    liquidadas = {linea.cargo.liquidacion_id for linea in cobro.lineas if linea.cargo.liquidacion_id is not None}
    if liquidadas:
        periodos = ", ".join(sorted(f"{db.get(Liquidacion, i).periodo:%m/%Y}" for i in liquidadas))
        raise ReglaNegocioError(f"No se puede anular: el cobro incluye cuotas ya liquidadas a los profesores "
                                f"(liquidación {periodos}). Para anularlo, primero hay que anular la liquidación.",
                                409)
    cobro.estado = EstadoCobro.ANULADO
    cobro.motivo_anulacion = motivo.strip()
    cobro.fecha_anulacion = datetime.now(UTC)
    cobro.anulado_por = usuario.id
    db.flush()
    for linea in cobro.lineas:
        if linea.cargo.estado != EstadoCargo.ANULADO:
            _recalcular_estado(db, linea.cargo)
    db.commit()
    db.refresh(cobro)
    return cobro


def obtener(db: Session, cobro_id: int) -> Cobro:
    cobro = db.get(Cobro, cobro_id)
    if cobro is None:
        raise NoEncontradoError("Cobro inexistente")
    return cobro


def comprobante(db: Session, cobro_id: int) -> dict:
    cobro = obtener(db, cobro_id)
    socio = cobro.socio
    return {
        "numero": f"0001-{cobro.id:08d}",
        "cobro_id": cobro.id,
        "fecha_hora": cobro.fecha_hora,
        "socio_id": socio.id,
        "numero_socio": socio.numero_socio,
        "socio": socio.persona.nombre_completo,
        "dni": socio.persona.dni,
        "categoria": socio.categoria.nombre,
        "arancel": socio.arancel.nombre,
        "atendio": cobro.usuario.persona.nombre_completo,
        "lineas": [{
            "cargo_id": linea.cargo_id, "concepto": linea.cargo.detalle, "monto_nominal": linea.monto_nominal,
            "descuento_pct": linea.descuento_pct, "motivo_descuento": linea.motivo_descuento,
            "autorizado_por": linea.autorizante.persona.nombre_completo if linea.autorizante else None,
            "monto_cobrado": linea.monto_cobrado} for linea in cobro.lineas],
        "pagos": [{"metodo": p.metodo.nombre, "monto": p.monto} for p in cobro.pagos],
        "total": cobro.monto_total,
        "total_en_letras": numero_a_letras(cobro.monto_total),
        "estado": cobro.estado.value,
        "motivo_anulacion": cobro.motivo_anulacion,
        "fecha_anulacion": cobro.fecha_anulacion,
        "anulado_por": cobro.anulador.persona.nombre_completo if cobro.anulador else None,
    }
