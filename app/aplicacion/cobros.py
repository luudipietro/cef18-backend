"""Casos de uso de los COBROS: aplicación de pagos a cargos, descuentos, métodos de pago, anulación,
corrección de la fecha e historial."""
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.orm import Session

from app.infraestructura.config import get_settings
from app.dominio.errores import NoEncontradoError, ReglaNegocioError
from app.dominio import (Cargo, Cobro, CobroCambioFecha, CobroCargo, CobroMetodoPago, EstadoCargo, EstadoCobro,
                         Liquidacion, MetodoPago, Persona, Producto, Rol, Socio, TipoProducto, Usuario)
from app.aplicacion.dto import CambioFechaIn, CobroIn
from app.aplicacion.fechas import HORA_CLUB, MINIMA, ZONA, a_hora_club, ahora, hoy_club
from app.aplicacion.numeros_letras import numero_a_letras
from app.aplicacion.socios import _concepto_corto, _normalizada, _sin_tildes

CENT = Decimal("0.01")


def _redondear(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def registrar_cobro(db: Session, datos: CobroIn, usuario: Usuario, exigir_caja: bool = True) -> Cobro:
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
    if datos.fecha_hora is not None:
        # Cobro de otro día: queda con esa fecha y con el registro de quién, cuándo y por qué.
        fecha = _validar_fecha(datos.fecha_hora)
        motivo = (datos.motivo_fecha or "").strip()
        if len(motivo) < 3:
            raise ReglaNegocioError("Para registrar un cobro con otra fecha hay que indicar el motivo")
        cobro.fecha_hora = fecha
        cobro.cambios_fecha.append(CobroCambioFecha(fecha_anterior=ahora(), fecha_nueva=fecha, motivo=motivo,
                                                    al_registrar=True, usuario_id=usuario.id))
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
    _validar_cuotas_en_orden(db, socio, cargos, datos)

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
    # Caja diaria: el efectivo de hoy entra en la caja de hoy, que tiene que estar abierta
    hoy = datos.fecha_hora is None or a_hora_club(datos.fecha_hora).astimezone(HORA_CLUB).date() == hoy_club()
    if exigir_caja and hoy and any(metodos[p.metodo_pago_id].es_efectivo for p in cobro.pagos if p.monto > 0):
        from app.aplicacion.caja import exigir_caja_abierta_hoy
        exigir_caja_abierta_hoy(db, "cobrar en efectivo")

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


def _validar_cuotas_en_orden(db: Session, socio: Socio, cargos: dict[int, Cargo], datos: CobroIn) -> None:
    """RN-20: las cuotas se cobran en orden. Para cobrar (aunque sea una parte de) una cuota, las de meses anteriores
    tienen que estar pagadas o anuladas, o cancelarse completas en este mismo cobro."""
    if not get_settings().cuotas_en_orden:
        return
    cuotas = [c for c in cargos.values() if c.producto.tipo == TipoProducto.CUOTA]
    if not cuotas:
        return
    ultima = max(cuotas, key=lambda c: c.periodo or "")
    completas = {x.cargo_id for x in datos.lineas
                 if x.monto_nominal is None or x.monto_nominal >= cargos[x.cargo_id].saldo}
    anteriores = db.scalars(select(Cargo).join(Producto, Producto.id == Cargo.producto_id).where(
        Cargo.socio_id == socio.id, Producto.tipo == TipoProducto.CUOTA, Cargo.periodo < ultima.periodo,
        Cargo.estado.in_((EstadoCargo.PENDIENTE, EstadoCargo.PARCIAL))).order_by(Cargo.periodo)).unique()
    for anterior in anteriores:
        if anterior.id not in completas:
            raise ReglaNegocioError(f"Las cuotas se cobran en orden: para cobrar «{ultima.detalle}» primero hay que "
                                    f"cobrar completa o anular «{anterior.detalle}»")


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
    _exigir_no_liquidado(db, cobro, "anular")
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


def _validar_fecha(fecha_hora: datetime) -> datetime:
    fecha = a_hora_club(fecha_hora)
    if fecha > ahora() + timedelta(minutes=1):
        raise ReglaNegocioError("La fecha del cobro no puede ser futura")
    if fecha < MINIMA:
        raise ReglaNegocioError("Fecha del cobro inválida")
    return fecha


def _exigir_no_liquidado(db: Session, cobro: Cobro, accion: str) -> None:
    """Regla 10: lo que ya se liquidó a los profesores no se puede modificar."""
    liquidadas = {linea.cargo.liquidacion_id for linea in cobro.lineas if linea.cargo.liquidacion_id is not None}
    if liquidadas:
        periodos = ", ".join(sorted(f"{db.get(Liquidacion, i).periodo:%m/%Y}" for i in liquidadas))
        raise ReglaNegocioError(f"No se puede {accion}: el cobro incluye cuotas ya liquidadas a los profesores "
                                f"(liquidación {periodos}). Para hacerlo, primero hay que anular la liquidación.",
                                409)


def cambiar_fecha(db: Session, cobro_id: int, datos: CambioFechaIn, usuario: Usuario) -> Cobro:
    """Corrige la fecha de un cobro mal cargado o registrado otro día. Queda el historial de cada cambio."""
    cobro = obtener(db, cobro_id)
    if cobro.estado == EstadoCobro.ANULADO:
        raise ReglaNegocioError("No se puede cambiar la fecha de un cobro anulado", 409)
    _exigir_no_liquidado(db, cobro, "cambiar la fecha")
    fecha = _validar_fecha(datos.fecha_hora)
    if fecha == cobro.fecha_hora:
        raise ReglaNegocioError("La fecha nueva es igual a la actual")
    cobro.cambios_fecha.append(CobroCambioFecha(fecha_anterior=cobro.fecha_hora, fecha_nueva=fecha,
                                                motivo=datos.motivo.strip(), usuario_id=usuario.id))
    cobro.fecha_hora = fecha
    db.commit()
    db.refresh(cobro)
    return cobro


def listar(db: Session, desde: date | None = None, hasta: date | None = None, q: str = "",
           estado: EstadoCobro | None = None, limite: int = 500) -> list[dict]:
    """Historial de cobros (más nuevos primero), por fecha del club, socio (apellido o DNI) o Nº de comprobante."""
    dia = cast(func.timezone(ZONA, Cobro.fecha_hora), Date)
    consulta = select(Cobro).join(Persona, Persona.id == Cobro.socio_id)
    if desde is not None:
        consulta = consulta.where(dia >= desde)
    if hasta is not None:
        consulta = consulta.where(dia <= hasta)
    if estado is not None:
        consulta = consulta.where(Cobro.estado == estado)
    q = " ".join(q.split())
    if q:
        digitos = q.removeprefix("0001-").replace(".", "").replace("-", "")
        if digitos.isdigit():
            filtros = [Persona.dni.startswith(digitos)]
            if len(digitos) <= 9:
                filtros.append(Cobro.id == int(digitos))
            consulta = consulta.where(or_(*filtros))
        else:
            patron = f"%{_sin_tildes(q.lower())}%"
            completo = func.concat(Persona.apellido, " ", Persona.nombre)
            consulta = consulta.where(_normalizada(completo).like(patron))
    cobros = db.scalars(consulta.order_by(Cobro.fecha_hora.desc(), Cobro.id.desc()).limit(limite)).unique()
    return [{"id": c.id, "numero": f"0001-{c.id:08d}", "fecha_hora": c.fecha_hora, "socio_id": c.socio_id,
             "numero_socio": c.socio.numero_socio, "socio": c.socio.persona.nombre_completo,
             "conceptos": " + ".join(_concepto_corto(x.cargo.detalle) for x in c.lineas),
             "metodos": " + ".join(p.metodo.nombre for p in c.pagos), "monto_total": c.monto_total,
             "estado": c.estado.value, "atendio": c.usuario.persona.nombre_completo,
             "fecha_corregida": bool(c.cambios_fecha)} for c in cobros]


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
        "cambios_fecha": [{"fecha_anterior": x.fecha_anterior, "fecha_nueva": x.fecha_nueva, "motivo": x.motivo,
                           "al_registrar": x.al_registrar, "usuario": x.usuario.persona.nombre_completo,
                           "fecha_hora": x.fecha_hora} for x in cobro.cambios_fecha],
    }
