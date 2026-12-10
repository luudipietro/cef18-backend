"""Casos de uso de la CAJA DIARIA: apertura con fondo fijo, egresos, cierre y arqueo.

Los ingresos son los cobros VIGENTES del día (hora del club) por la parte pagada en efectivo: no se copian, así que
anular un cobro o cambiarle la fecha se refleja solo, aunque la caja de ese día ya esté cerrada. En ese caso la caja
conserva la foto del cierre y muestra la diferencia actual y los cambios posteriores.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import Date, cast, func, or_, select, update
from sqlalchemy.orm import Session

from app.aplicacion.dto import CierreCajaIn, EgresoIn
from app.aplicacion.fechas import HORA_CLUB, ZONA, a_hora_club, ahora, hoy_club
from app.dominio import (Caja, Cobro, CobroCambioFecha, ConceptoEgreso, EstadoCaja, EstadoCobro, EstadoMovimiento,
                         Liquidacion, MovimientoCaja, Profesor, Socio, Usuario)
from app.dominio.errores import NoEncontradoError, ReglaNegocioError
from app.infraestructura.config import get_settings

CONCEPTOS = {ConceptoEgreso.GASTO: "Gasto", ConceptoEgreso.ADELANTO: "Adelanto a profesor",
             ConceptoEgreso.DEVOLUCION: "Devolución"}


def _dia(columna):
    return cast(func.timezone(ZONA, columna), Date)


def _fecha_club(fh: datetime) -> date:
    return a_hora_club(fh).astimezone(HORA_CLUB).date()


def _nombre(u: Usuario | None) -> str | None:
    return u.persona.nombre_completo if u is not None else None


def caja_de(db: Session, fecha: date) -> Caja | None:
    return db.scalar(select(Caja).where(Caja.fecha == fecha))


def exigir_caja_abierta_hoy(db: Session, que: str) -> None:
    """Para cobrar en efectivo o cargar un egreso de hoy, la caja de hoy tiene que estar abierta (con su fondo).

    Si ya se cerró, se permite igual: el arqueo se recalcula y el movimiento figura como posterior al cierre.
    """
    if get_settings().caja_exige_apertura and caja_de(db, hoy_club()) is None:
        raise ReglaNegocioError(f"La caja de hoy no está abierta: abrila con el fondo inicial antes de {que}.", 409)


# ---------------------------------------------------------------- consulta del día

def _cobros_del_dia(db: Session, fecha: date) -> list[Cobro]:
    return list(db.scalars(select(Cobro).where(_dia(Cobro.fecha_hora) == fecha)
                           .order_by(Cobro.fecha_hora, Cobro.id)).unique())


def _efectivo(cobro: Cobro) -> Decimal:
    return sum((p.monto for p in cobro.pagos if p.metodo.es_efectivo), Decimal(0))


def _egresos_del_dia(db: Session, fecha: date) -> list[MovimientoCaja]:
    return list(db.scalars(select(MovimientoCaja).where(_dia(MovimientoCaja.fecha_hora) == fecha)
                           .order_by(MovimientoCaja.fecha_hora, MovimientoCaja.id)).unique())


def _persona_egreso(m: MovimientoCaja) -> str | None:
    if m.profesor is not None:
        return m.profesor.persona.nombre_completo
    if m.socio is not None:
        return f"{m.socio.persona.nombre_completo} ({m.socio.numero_socio:04d})"
    return None


def _cambios_posteriores(db: Session, fecha: date, caja: Caja, cobros: list[Cobro],
                         egresos: list[MovimientoCaja]) -> list[dict]:
    """Lo que cambió en el efectivo del día después de cerrar la caja (según las marcas de tiempo guardadas)."""
    t = caja.fecha_cierre
    cambios: list[dict] = []
    for m in egresos:
        if m.fecha_registro > t:
            cambios.append({"fecha_hora": m.fecha_registro, "usuario": _nombre(m.usuario), "monto": -m.monto,
                            "texto": f"Egreso cargado después del cierre: {CONCEPTOS[m.concepto]}"
                                     f"{' · ' + _persona_egreso(m) if _persona_egreso(m) else ''}"})
        if m.estado == EstadoMovimiento.ANULADO and m.fecha_anulacion > t and m.fecha_registro <= t:
            cambios.append({"fecha_hora": m.fecha_anulacion, "usuario": _nombre(m.anulador), "monto": m.monto,
                            "texto": f"Egreso anulado: {CONCEPTOS[m.concepto]} ({m.motivo_anulacion})"})
    for c in cobros:
        efectivo = _efectivo(c)
        if not efectivo:
            continue
        registrado = c.cambios_fecha[0].fecha_hora if c.cambios_fecha and c.cambios_fecha[0].al_registrar \
            else c.fecha_hora
        entro_despues = registrado > t or any(x.fecha_hora > t and _fecha_club(x.fecha_nueva) == fecha
                                              and not x.al_registrar for x in c.cambios_fecha)
        if entro_despues:
            cambios.append({"fecha_hora": max(registrado, *(x.fecha_hora for x in c.cambios_fecha)),
                            "usuario": _nombre(c.usuario), "monto": efectivo,
                            "texto": f"Cobro Nº 0001-{c.id:08d} registrado o pasado a este día después del cierre"})
        if c.estado == EstadoCobro.ANULADO and c.fecha_anulacion > t and not entro_despues:
            cambios.append({"fecha_hora": c.fecha_anulacion, "usuario": _nombre(c.anulador), "monto": -efectivo,
                            "texto": f"Cobro Nº 0001-{c.id:08d} anulado ({c.motivo_anulacion})"})
    # Cobros que estaban en este día y se pasaron a otro después del cierre
    salidos = db.scalars(select(CobroCambioFecha).where(CobroCambioFecha.fecha_hora > t,
                                                        _dia(CobroCambioFecha.fecha_anterior) == fecha,
                                                        _dia(CobroCambioFecha.fecha_nueva) != fecha,
                                                        CobroCambioFecha.al_registrar.is_(False))).all()
    for x in salidos:
        efectivo = _efectivo(x.cobro)
        if efectivo and x.cobro.estado == EstadoCobro.VIGENTE:
            cambios.append({"fecha_hora": x.fecha_hora, "usuario": _nombre(x.usuario), "monto": -efectivo,
                            "texto": f"Cobro Nº 0001-{x.cobro_id:08d} pasado al "
                                     f"{_fecha_club(x.fecha_nueva):%d/%m/%Y} ({x.motivo})"})
    return sorted(cambios, key=lambda c: c["fecha_hora"])


def _lineas_del_cobro(c: Cobro) -> list[dict]:
    """Una fila por cada cargo que cancela el cobro, como en la hoja «Pagos» de la planilla: socio, categoría,
    concepto, importe y la forma de pago del cobro (todos los medios, no solo el efectivo)."""
    socio = c.socio
    metodos = " + ".join(p.metodo.nombre for p in c.pagos)
    filas = []
    for x in c.lineas:
        cargo = x.cargo
        es_cuota = cargo.periodo is not None
        filas.append({
            "cobro_id": c.id, "fecha_hora": c.fecha_hora, "socio_id": socio.id, "socio": socio.persona.nombre_completo,
            "numero_socio": socio.numero_socio, "categoria": socio.categoria.nombre,
            "categoria_orden": socio.categoria.anio_referencia, "concepto": cargo.detalle,
            # Para ordenar por concepto: primero el seguro y después las cuotas, por mes.
            "concepto_orden": f"{'1' if es_cuota else '0'}-{cargo.periodo or ''}-{cargo.detalle}",
            "importe": x.monto_cobrado, "metodos": metodos,
            "efectivo": all(p.metodo.es_efectivo for p in c.pagos),
            "estado": c.estado.value, "usuario": _nombre(c.usuario)})
    return filas


def dia(db: Session, fecha: date) -> dict:
    caja = caja_de(db, fecha)
    cobros = _cobros_del_dia(db, fecha)
    egresos = _egresos_del_dia(db, fecha)

    movimientos: list[dict] = []
    lineas: list[dict] = []
    otros: dict[str, dict] = {}
    ingresos = Decimal(0)
    for c in cobros:
        vigente = c.estado == EstadoCobro.VIGENTE
        lineas.extend(_lineas_del_cobro(c))
        for p in c.pagos:
            if not p.metodo.es_efectivo and vigente:
                o = otros.setdefault(p.metodo.nombre, {"metodo": p.metodo.nombre, "cantidad": 0, "total": Decimal(0)})
                o["cantidad"] += 1
                o["total"] += p.monto
        efectivo = _efectivo(c)
        if not efectivo:
            continue
        if vigente:
            ingresos += efectivo
        movimientos.append({
            "tipo": "COBRO", "id": c.id, "fecha_hora": c.fecha_hora, "monto": efectivo,
            "descripcion": f"Cobro Nº 0001-{c.id:08d} · {c.socio.persona.nombre_completo}",
            "detalle": "Parte en efectivo" if efectivo != c.monto_total else None,
            "estado": c.estado.value, "motivo_anulacion": c.motivo_anulacion, "usuario": _nombre(c.usuario),
            "anulable": False, "fecha_registro": None})
    egresado = Decimal(0)
    for m in egresos:
        vigente = m.estado == EstadoMovimiento.VIGENTE
        if vigente:
            egresado += m.monto
        persona = _persona_egreso(m)
        movimientos.append({
            "tipo": "EGRESO", "id": m.id, "fecha_hora": m.fecha_hora, "monto": -m.monto, "concepto": m.concepto.value,
            "descripcion": CONCEPTOS[m.concepto] + (f" · {persona}" if persona else ""), "detalle": m.detalle,
            "estado": m.estado.value, "motivo_anulacion": m.motivo_anulacion, "usuario": _nombre(m.usuario),
            "anulable": vigente and m.liquidacion_id is None,
            "descontado": m.liquidacion_id is not None,
            "fecha_registro": m.fecha_registro if _fecha_club(m.fecha_registro) != fecha else None})
    movimientos.sort(key=lambda x: x["fecha_hora"])

    fondo = caja.fondo_inicial if caja else Decimal(0)
    saldo = fondo + ingresos - egresado
    sin_cerrar = db.scalars(select(Caja.fecha).where(Caja.estado == EstadoCaja.ABIERTA, Caja.fecha < hoy_club())
                            .order_by(Caja.fecha)).all()
    datos = {
        "fecha": fecha, "es_hoy": fecha == hoy_club(), "estado": caja.estado.value if caja else "SIN_ABRIR",
        "fondo_inicial": fondo, "ingresos": ingresos, "egresos": egresado, "saldo": saldo,
        "abierta_por": _nombre(caja.abridor) if caja else None, "fecha_apertura": caja.fecha_apertura if caja else None,
        "movimientos": movimientos, "cobros": lineas, "otros_medios": sorted(otros.values(), key=lambda o: o["metodo"]),
        "dias_sin_cerrar": [d for d in sin_cerrar if d != fecha],
        "cierre": None, "cambios_posteriores": [],
    }
    if caja and caja.estado == EstadoCaja.CERRADA:
        datos["cierre"] = {"efectivo_contado": caja.efectivo_contado, "saldo_esperado": caja.saldo_esperado,
                           "diferencia": caja.diferencia, "observacion": caja.observacion,
                           "cerrada_por": _nombre(caja.cerrador), "fecha_cierre": caja.fecha_cierre,
                           "diferencia_actual": caja.efectivo_contado - saldo}
        datos["cambios_posteriores"] = _cambios_posteriores(db, fecha, caja, cobros, egresos)
    return datos


# ---------------------------------------------------------------- operaciones

def abrir(db: Session, fondo: Decimal, usuario: Usuario) -> Caja:
    hoy = hoy_club()
    existente = caja_de(db, hoy)
    if existente is not None:
        estado = "abierta" if existente.estado == EstadoCaja.ABIERTA else "cerrada"
        raise ReglaNegocioError(f"La caja de hoy ya está {estado}.", 409)
    caja = Caja(fecha=hoy, fondo_inicial=fondo, abierta_por=usuario.id)
    db.add(caja)
    db.commit()
    db.refresh(caja)
    return caja


def registrar_egreso(db: Session, datos: EgresoIn, usuario: Usuario) -> MovimientoCaja:
    hoy = hoy_club()
    fecha = datos.fecha or hoy
    if fecha > hoy:
        raise ReglaNegocioError("La fecha del egreso no puede ser futura")
    if fecha.year < 2020:
        raise ReglaNegocioError("Fecha del egreso inválida")
    if fecha == hoy:
        exigir_caja_abierta_hoy(db, "cargar un egreso")
        fecha_hora = ahora()
    else:
        # Egreso olvidado de otro día: queda al final de ese día; fecha_registro dice cuándo se cargó
        fecha_hora = datetime.combine(fecha, time(23, 59), HORA_CLUB)

    detalle = (datos.detalle or "").strip() or None
    mov = MovimientoCaja(fecha_hora=fecha_hora, concepto=datos.concepto, monto=datos.monto, detalle=detalle,
                         usuario_id=usuario.id)
    if datos.concepto == ConceptoEgreso.ADELANTO:
        if datos.profesor_id is None or db.get(Profesor, datos.profesor_id) is None:
            raise ReglaNegocioError("Para un adelanto hay que elegir el profesor")
        mov.profesor_id = datos.profesor_id
    elif datos.concepto == ConceptoEgreso.DEVOLUCION:
        if datos.socio_id is None or db.get(Socio, datos.socio_id) is None:
            raise ReglaNegocioError("Para una devolución hay que elegir el socio")
        mov.socio_id = datos.socio_id
        if detalle is None:
            raise ReglaNegocioError("Indicá el motivo de la devolución")
    elif detalle is None or len(detalle) < 3:
        raise ReglaNegocioError("Indicá en qué se gastó")
    db.add(mov)
    db.commit()
    db.refresh(mov)
    return mov


def obtener_egreso(db: Session, movimiento_id: int) -> MovimientoCaja:
    mov = db.get(MovimientoCaja, movimiento_id)
    if mov is None:
        raise NoEncontradoError("Egreso inexistente")
    return mov


def anular_egreso(db: Session, movimiento_id: int, motivo: str, usuario: Usuario) -> MovimientoCaja:
    mov = obtener_egreso(db, movimiento_id)
    if mov.estado == EstadoMovimiento.ANULADO:
        raise ReglaNegocioError("El egreso ya está anulado", 409)
    if mov.liquidacion_id is not None:
        liq = db.get(Liquidacion, mov.liquidacion_id)
        raise ReglaNegocioError(f"No se puede anular: el adelanto ya se descontó en la liquidación "
                                f"{liq.periodo:%m/%Y}. Para hacerlo, primero hay que anular la liquidación.", 409)
    mov.estado = EstadoMovimiento.ANULADO
    mov.motivo_anulacion = motivo.strip()
    mov.fecha_anulacion = ahora()
    mov.anulado_por = usuario.id
    db.commit()
    db.refresh(mov)
    return mov


def cerrar(db: Session, fecha: date, datos: CierreCajaIn, usuario: Usuario) -> Caja:
    caja = caja_de(db, fecha)
    if caja is None:
        raise ReglaNegocioError(f"La caja del {fecha:%d/%m/%Y} no se abrió", 409)
    if caja.estado == EstadoCaja.CERRADA:
        raise ReglaNegocioError(f"La caja del {fecha:%d/%m/%Y} ya está cerrada", 409)
    saldo = dia(db, fecha)["saldo"]
    diferencia = datos.efectivo_contado - saldo
    observacion = (datos.observacion or "").strip() or None
    if diferencia != 0 and (observacion is None or len(observacion) < 3):
        raise ReglaNegocioError("Hay una diferencia entre lo contado y el saldo: indicá una observación")
    caja.estado = EstadoCaja.CERRADA
    caja.efectivo_contado = datos.efectivo_contado
    caja.saldo_esperado = saldo
    caja.diferencia = diferencia
    caja.observacion = observacion
    caja.cerrada_por = usuario.id
    caja.fecha_cierre = ahora()
    db.commit()
    db.refresh(caja)
    return caja


def profesores(db: Session) -> list[dict]:
    from app.aplicacion.profesores import listar
    return [{"id": p.id, "nombre": p.persona.nombre_completo} for p in listar(db)]


def devoluciones_de(db: Session, socio_id: int) -> list[MovimientoCaja]:
    return list(db.scalars(select(MovimientoCaja).where(MovimientoCaja.socio_id == socio_id)
                           .order_by(MovimientoCaja.fecha_hora.desc())).unique())


# ---------------------------------------------------------------- adelantos en la liquidación

def adelantos_a_descontar(db: Session, fecha_hasta: date) -> list[MovimientoCaja]:
    """Adelantos vigentes, todavía no descontados, entregados hasta el día de cierre de la liquidación."""
    return list(db.scalars(select(MovimientoCaja).where(
        MovimientoCaja.concepto == ConceptoEgreso.ADELANTO, MovimientoCaja.estado == EstadoMovimiento.VIGENTE,
        MovimientoCaja.liquidacion_id.is_(None), _dia(MovimientoCaja.fecha_hora) <= fecha_hasta)
        .order_by(MovimientoCaja.fecha_hora)).unique())


def adelantos_descontados(db: Session, liquidacion_id: int) -> list[MovimientoCaja]:
    return list(db.scalars(select(MovimientoCaja).where(MovimientoCaja.liquidacion_id == liquidacion_id)
                           .order_by(MovimientoCaja.fecha_hora)).unique())


def marcar_adelantos(db: Session, liquidacion_id: int, ids: list[int]) -> bool:
    """Marca los adelantos como descontados; False si alguno cambió mientras tanto (anulado o ya descontado)."""
    if not ids:
        return True
    marcados = db.execute(update(MovimientoCaja).where(
        MovimientoCaja.id.in_(ids), MovimientoCaja.liquidacion_id.is_(None),
        MovimientoCaja.estado == EstadoMovimiento.VIGENTE).values(liquidacion_id=liquidacion_id)).rowcount
    return marcados == len(ids)


def liberar_adelantos(db: Session, liquidacion_id: int) -> None:
    db.execute(update(MovimientoCaja).where(MovimientoCaja.liquidacion_id == liquidacion_id)
               .values(liquidacion_id=None))
