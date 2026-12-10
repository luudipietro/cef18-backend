"""Casos de uso de la LIQUIDACIÓN del pago a profesores (regla 10).

- Se liquida por categoría y tipo de cuota (arancel): cada cuota vale el monto fijo del arancel con que se generó
  (`arancel.monto_profesor`); la categoría es la del socio al momento de liquidar.
- Una cuota entra cuando queda PAGADA, en la liquidación cuyo rango (desde–hasta) incluye su último cobro vigente.
  Pagada en partes cuenta entera; el descuento se refleja: importe = unitario × cobrado / valor de la cuota.
- Las becas (cuotas de $ 0, sin cobro) no entran. Una cuota se liquida una sola vez (cargo.liquidacion_id).
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Date, cast, func, select, update
from sqlalchemy.orm import Session

from app.aplicacion import caja as svc_caja
from app.aplicacion.dto import LiquidacionGenerar
from app.aplicacion.fechas import ZONA, hoy_club
from app.aplicacion.profesores import profesores_por_categoria
from app.dominio import (Arancel, Cargo, Categoria, Cobro, CobroCargo, EstadoCargo, EstadoCobro, EstadoLiquidacion,
                         Liquidacion, LiquidacionDetalle, Persona, Producto, Socio, TipoProducto, Usuario)
from app.dominio.errores import NoEncontradoError, ReglaNegocioError

CENT = Decimal("0.01")


def _redondear(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def _periodo_a_fecha(periodo: str) -> date:
    anio, mes = periodo.split("-")
    return date(int(anio), int(mes), 1)


@dataclass
class CuotaLiquidable:
    cargo_id: int
    socio_id: int
    categoria_id: int
    arancel_id: int
    periodo: str
    valor: Decimal         # monto_total de la cuota (lo que valía al generarse)
    cobrado: Decimal       # Σ monto_cobrado de sus cobros vigentes (con descuentos)
    fecha_ultimo_cobro: date


def _cuotas(db: Session, *, fecha_desde: date | None = None, fecha_hasta: date | None = None,
            liquidacion_id: int | None = None) -> list[CuotaLiquidable]:
    """Cuotas pendientes de liquidar pagadas entre `fecha_desde` y `fecha_hasta`, o las marcadas con `liquidacion_id`.

    Es el único lugar donde se decide qué cuotas entran: lo usan el cálculo, el cierre y el detalle.
    """
    cobros = (select(CobroCargo.cargo_id,
                     func.max(Cobro.fecha_hora).label("ultimo"),
                     func.sum(CobroCargo.monto_cobrado).label("cobrado"))
              .join(Cobro, Cobro.id == CobroCargo.cobro_id)
              .where(Cobro.estado == EstadoCobro.VIGENTE)
              .group_by(CobroCargo.cargo_id).subquery())
    fecha_ultimo = cast(func.timezone(ZONA, cobros.c.ultimo), Date)
    q = (select(Cargo.id, Cargo.socio_id, Socio.categoria_id, func.coalesce(Cargo.arancel_id, Socio.arancel_id),
                Cargo.periodo, Cargo.monto_total, cobros.c.cobrado, fecha_ultimo)
         .join(cobros, cobros.c.cargo_id == Cargo.id)  # sin cobros vigentes (becas) no entra
         .join(Producto, Producto.id == Cargo.producto_id)
         .join(Socio, Socio.id == Cargo.socio_id)
         .where(Producto.tipo == TipoProducto.CUOTA, Cargo.estado == EstadoCargo.PAGADO))
    if liquidacion_id is not None:
        q = q.where(Cargo.liquidacion_id == liquidacion_id)
    else:
        q = q.where(Cargo.liquidacion_id.is_(None), fecha_ultimo <= fecha_hasta)
        if fecha_desde is not None:
            q = q.where(fecha_ultimo >= fecha_desde)
    return [CuotaLiquidable(*fila) for fila in db.execute(q.order_by(Cargo.periodo, Cargo.id)).all()]


def importe_cuota(unitario: Decimal, cuota: CuotaLiquidable) -> Decimal:
    if cuota.valor <= 0:
        return Decimal(0)
    return _redondear(unitario * cuota.cobrado / cuota.valor)


def _calcular(db: Session, liq: Liquidacion) -> list[int]:
    """Rehace el detalle de un borrador. Devuelve los ids de las cuotas que entraron."""
    cuotas = _cuotas(db, fecha_desde=liq.fecha_desde, fecha_hasta=liq.fecha_hasta)
    unitarios = {a.id: a.monto_profesor for a in db.scalars(select(Arancel))}
    grupos: dict[tuple[int, int], list[CuotaLiquidable]] = defaultdict(list)
    for c in cuotas:
        grupos[(c.categoria_id, c.arancel_id)].append(c)
    liq.detalles.clear()
    db.flush()
    for (categoria_id, arancel_id), lista in sorted(grupos.items()):
        unitario = unitarios[arancel_id]
        bruto = unitario * len(lista)
        importe = sum((importe_cuota(unitario, c) for c in lista), Decimal(0))
        liq.detalles.append(LiquidacionDetalle(
            categoria_id=categoria_id, arancel_id=arancel_id, cantidad_cuotas=len(lista), monto_unitario=unitario,
            importe_bruto=bruto, descuento=bruto - importe, importe=importe,
            total_cobrado=sum((c.cobrado for c in lista), Decimal(0))))
    liq.total = sum((d.importe for d in liq.detalles), Decimal(0))
    db.flush()
    return [c.cargo_id for c in cuotas]


def listar(db: Session) -> list[Liquidacion]:
    return list(db.scalars(select(Liquidacion).order_by(Liquidacion.periodo.desc(), Liquidacion.id.desc())).unique())


def obtener(db: Session, liquidacion_id: int) -> Liquidacion:
    liq = db.get(Liquidacion, liquidacion_id)
    if liq is None:
        raise NoEncontradoError("Liquidación inexistente")
    return liq


def _ultima_cerrada(db: Session) -> Liquidacion | None:
    return db.scalars(select(Liquidacion).where(Liquidacion.estado == EstadoLiquidacion.CERRADA)
                      .order_by(Liquidacion.fecha_hasta.desc())).first()


def generar_borrador(db: Session, datos: LiquidacionGenerar, usuario: Usuario) -> Liquidacion:
    periodo = _periodo_a_fecha(datos.periodo)
    vigentes = db.scalars(select(Liquidacion).where(Liquidacion.estado != EstadoLiquidacion.ANULADA)).all()
    if any(l.periodo == periodo for l in vigentes):
        raise ReglaNegocioError(f"Ya existe una liquidación de {periodo:%m/%Y}. Para rehacerla, primero anulala.", 409)
    borrador = next((l for l in vigentes if l.estado == EstadoLiquidacion.BORRADOR), None)
    if borrador is not None:
        raise ReglaNegocioError(f"Hay una liquidación en borrador ({borrador.periodo:%m/%Y}): cerrala o anulala "
                                "antes de generar otra.", 409)
    posteriores = [l for l in vigentes if l.periodo > periodo]
    if posteriores:
        raise ReglaNegocioError(f"Ya hay una liquidación de un período posterior ({posteriores[0].periodo:%m/%Y}).",
                                409)
    anterior = _ultima_cerrada(db)
    if anterior is not None and datos.fecha_hasta <= anterior.fecha_hasta:
        raise ReglaNegocioError(f"El día de cierre tiene que ser posterior al de la liquidación anterior "
                                f"({anterior.fecha_hasta:%d/%m/%Y}).")
    # Por defecto, desde el día siguiente al último cierre. La primera, sin «desde», toma el cobro más viejo.
    desde = datos.fecha_desde or (anterior.fecha_hasta + timedelta(days=1) if anterior else None)
    if desde is None:
        fechas = [c.fecha_ultimo_cobro for c in _cuotas(db, fecha_hasta=datos.fecha_hasta)]
        desde = min(fechas, default=datos.fecha_hasta)
    if desde > datos.fecha_hasta:
        raise ReglaNegocioError(f"El día de inicio ({desde:%d/%m/%Y}) no puede ser posterior al de cierre "
                                f"({datos.fecha_hasta:%d/%m/%Y}).")
    liq = Liquidacion(periodo=periodo, fecha_desde=desde, fecha_hasta=datos.fecha_hasta, generada_por=usuario.id,
                      estado=EstadoLiquidacion.BORRADOR, total=Decimal(0))
    db.add(liq)
    db.flush()
    _calcular(db, liq)
    db.commit()
    db.refresh(liq)
    return liq


def _exigir_borrador(liq: Liquidacion) -> None:
    if liq.estado != EstadoLiquidacion.BORRADOR:
        raise ReglaNegocioError(f"La liquidación está {liq.estado.value.lower()}: ya no se puede modificar", 409)


def recalcular(db: Session, liquidacion_id: int) -> Liquidacion:
    """Vuelve a calcular un borrador (por ejemplo, después de cobrar más cuotas o cambiar montos por cuota)."""
    liq = obtener(db, liquidacion_id)
    _exigir_borrador(liq)
    _calcular(db, liq)
    db.commit()
    db.refresh(liq)
    return liq


def cerrar(db: Session, liquidacion_id: int, usuario: Usuario) -> Liquidacion:
    """Recalcula y marca las cuotas en la misma transacción: lo que se paga es exactamente lo que queda marcado."""
    liq = obtener(db, liquidacion_id)
    _exigir_borrador(liq)
    if liq.fecha_hasta > hoy_club():
        raise ReglaNegocioError(f"No se puede cerrar antes del día de cierre ({liq.fecha_hasta:%d/%m/%Y}).", 409)
    ids = _calcular(db, liq)
    if ids:
        marcadas = db.execute(update(Cargo).where(Cargo.id.in_(ids), Cargo.liquidacion_id.is_(None),
                                                  Cargo.estado == EstadoCargo.PAGADO)
                              .values(liquidacion_id=liq.id)).rowcount
        if marcadas != len(ids):
            db.rollback()
            raise ReglaNegocioError("Cambiaron los cobros mientras se cerraba la liquidación. Volvé a intentar.", 409)
    # Los adelantos a profesores entregados hasta el día de cierre quedan descontados en esta liquidación
    adelantos = [a.id for a in svc_caja.adelantos_a_descontar(db, liq.fecha_hasta)]
    if not svc_caja.marcar_adelantos(db, liq.id, adelantos):
        db.rollback()
        raise ReglaNegocioError("Cambiaron los adelantos mientras se cerraba la liquidación. Volvé a intentar.", 409)
    liq.estado = EstadoLiquidacion.CERRADA
    liq.cerrada_por = usuario.id
    liq.fecha_cierre = datetime.now(UTC)
    db.commit()
    db.refresh(liq)
    return liq


def anular(db: Session, liquidacion_id: int, motivo: str, usuario: Usuario) -> Liquidacion:
    """No se borra: queda con motivo, fecha y responsable. Sus cuotas quedan libres para la próxima liquidación."""
    liq = obtener(db, liquidacion_id)
    if liq.estado == EstadoLiquidacion.ANULADA:
        raise ReglaNegocioError("La liquidación ya está anulada", 409)
    db.execute(update(Cargo).where(Cargo.liquidacion_id == liq.id).values(liquidacion_id=None))
    svc_caja.liberar_adelantos(db, liq.id)
    liq.estado = EstadoLiquidacion.ANULADA
    liq.motivo_anulacion = motivo.strip()
    liq.anulada_por = usuario.id
    liq.fecha_anulacion = datetime.now(UTC)
    db.commit()
    db.refresh(liq)
    return liq


def detalle(db: Session, liq: Liquidacion) -> dict:
    """Liquidación agrupada por categoría, con sus profesores vigentes al día de cierre."""
    profesores = profesores_por_categoria(db, liq.fecha_hasta)
    categorias: dict[int, dict] = {}
    for d in sorted(liq.detalles, key=lambda d: (d.categoria.nombre, -d.monto_unitario, d.arancel.nombre)):
        cat = categorias.setdefault(d.categoria_id, {
            "categoria_id": d.categoria_id, "categoria": d.categoria.nombre,
            "profesores": profesores.get(d.categoria_id, []), "lineas": [], "cantidad_cuotas": 0,
            "importe_bruto": Decimal(0), "descuento": Decimal(0), "importe": Decimal(0)})
        cat["lineas"].append({"arancel_id": d.arancel_id, "arancel": d.arancel.nombre,
                              "cantidad_cuotas": d.cantidad_cuotas, "monto_unitario": d.monto_unitario,
                              "importe_bruto": d.importe_bruto, "descuento": d.descuento, "importe": d.importe,
                              "total_cobrado": d.total_cobrado})
        cat["cantidad_cuotas"] += d.cantidad_cuotas
        for k in ("importe_bruto", "descuento", "importe"):
            cat[k] += getattr(d, k)
    advertencias = []
    sin_monto = sorted({d.arancel.nombre for d in liq.detalles if d.monto_unitario == 0})
    if sin_monto:
        advertencias.append(f"Sin monto por cuota para el profesor: {', '.join(sin_monto)} (se liquida $ 0).")
    sin_profe = [c["categoria"] for c in categorias.values() if not c["profesores"]]
    if sin_profe:
        advertencias.append(f"Categorías sin profesor asignado: {', '.join(sin_profe)}.")
    if liq.estado == EstadoLiquidacion.BORRADOR:
        afuera = len(_cuotas(db, fecha_hasta=liq.fecha_desde - timedelta(days=1)))
        if afuera:
            advertencias.append(f"Quedan {afuera} cuota{'s' if afuera > 1 else ''} pagada{'s' if afuera > 1 else ''} "
                                f"antes del {liq.fecha_desde:%d/%m/%Y} sin liquidar: no entran en esta liquidación "
                                "(para incluirlas, anulala y generala con un «desde» anterior).")
    # Adelantos a profesores (caja diaria): se descuentan del total a pagar
    if liq.estado == EstadoLiquidacion.CERRADA:
        movimientos = svc_caja.adelantos_descontados(db, liq.id)
    elif liq.estado == EstadoLiquidacion.BORRADOR:
        movimientos = svc_caja.adelantos_a_descontar(db, liq.fecha_hasta)
    else:
        movimientos = []
    adelantos = [{"id": m.id, "fecha_hora": m.fecha_hora, "profesor_id": m.profesor_id,
                  "profesor": m.profesor.persona.nombre_completo, "monto": m.monto, "detalle": m.detalle}
                 for m in movimientos]
    total_adelantos = sum((m.monto for m in movimientos), Decimal(0))
    if total_adelantos > liq.total:
        advertencias.append("Los adelantos superan el total de la liquidación: el neto a pagar queda negativo.")
    return {"categorias": list(categorias.values()), "advertencias": advertencias, "adelantos": adelantos,
            "total_adelantos": total_adelantos, "neto": liq.total - total_adelantos}


def cuotas_de(db: Session, liq: Liquidacion) -> list[dict]:
    """Las cuotas que componen la liquidación (las marcadas si está cerrada; las que entrarían si es borrador)."""
    if liq.estado == EstadoLiquidacion.CERRADA:
        cuotas = _cuotas(db, liquidacion_id=liq.id)
    elif liq.estado == EstadoLiquidacion.BORRADOR:
        cuotas = _cuotas(db, fecha_desde=liq.fecha_desde, fecha_hasta=liq.fecha_hasta)
    else:
        return []
    unitarios = {d.arancel_id: d.monto_unitario for d in liq.detalles}
    socios = {s.id: s for s in db.scalars(select(Socio).join(Persona, Persona.id == Socio.id)
                                          .where(Socio.id.in_({c.socio_id for c in cuotas}))).unique()}
    categorias = {c.id: c.nombre for c in db.scalars(select(Categoria))}
    aranceles = {a.id: a.nombre for a in db.scalars(select(Arancel))}
    salida = []
    for c in cuotas:
        s = socios[c.socio_id]
        unitario = unitarios.get(c.arancel_id, Decimal(0))
        salida.append({"cargo_id": c.cargo_id, "socio_id": s.id, "numero_socio": s.numero_socio,
                       "socio": s.persona.nombre_completo, "categoria_id": c.categoria_id,
                       "categoria": categorias[c.categoria_id],
                       "arancel": aranceles[c.arancel_id], "periodo": c.periodo, "valor": c.valor,
                       "cobrado": c.cobrado, "fecha_ultimo_cobro": c.fecha_ultimo_cobro,
                       "importe": importe_cuota(unitario, c)})
    return sorted(salida, key=lambda x: (x["categoria"], x["socio"], x["periodo"]))
