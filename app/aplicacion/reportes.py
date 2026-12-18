"""Casos de uso del módulo de REPORTES (RF-14, RF-21). Solo consultan: no modifican nada.

- Seguros para la aseguradora: socios asegurados entre dos fechas. Con el seguro en cuotas, el socio entra al pagar
  la 1ª (RN-11: con la 1ª paga ya está cubierto); la 2ª no lo vuelve a listar.
- Deudores: la cuota del mes en curso cuenta como deuda recién desde el día 16 (RN-28); antes, hasta el mes anterior.
- Los reportes «por período» usan el período de cierre: del día siguiente a un cierre de liquidación hasta el próximo,
  como el «mes de cierre» de la planilla anterior. El período en curso va del último cierre hasta hoy.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.aplicacion import caja as svc_caja
from app.aplicacion import socios as svc_socios
from app.aplicacion.fechas import ZONA, hoy_club
from app.aplicacion.profesores import profesores_por_categoria
from app.dominio import (Caja, Cargo, Categoria, Cobro, CobroCargo, CobroMetodoPago, ConceptoEgreso, EstadoCaja,
                         EstadoCargo, EstadoCobro, EstadoLiquidacion, EstadoMovimiento, Liquidacion, MetodoPago,
                         ModalidadSeguro, MovimientoCaja, Producto, Socio, TipoProducto)
from app.dominio.errores import ReglaNegocioError

CERO = Decimal(0)
DIA_CORTE = 15          # hasta el 15 la cuota del mes todavía no se cuenta como deuda
MAX_DIAS = 400          # rango máximo de los reportes entre fechas


def _dia(columna):
    return cast(func.timezone(ZONA, columna), Date)


def _validar_rango(desde: date, hasta: date) -> None:
    if desde > hasta:
        raise ReglaNegocioError("La fecha «desde» no puede ser posterior a la fecha «hasta»")
    if (hasta - desde).days > MAX_DIAS:
        raise ReglaNegocioError(f"Elegí un rango de hasta {MAX_DIAS} días")


def _mes_siguiente(clave: str) -> str:
    anio, mes = int(clave[:4]), int(clave[5:7])
    return f"{anio + mes // 12}-{mes % 12 + 1:02d}"


def _mes_anterior(d: date) -> str:
    return f"{d.year - 1}-12" if d.month == 1 else f"{d.year}-{d.month - 1:02d}"


# ---------------------------------------------------------------- períodos de cierre

@dataclass
class Periodo:
    clave: str                  # «AAAA-MM»: el mes de la liquidación
    desde: date
    hasta: date
    estado: str                 # CERRADA / BORRADOR (de su liquidación) o EN_CURSO (todavía sin liquidación)
    liquidacion_id: int | None


def periodos_de_cierre(db: Session) -> list[Periodo]:
    """Períodos de cierre, del más viejo al más nuevo.

    Cada uno va del día siguiente al cierre anterior hasta su día de cierre (el primero, desde el «desde» de su
    liquidación). Después del último cierre queda el período en curso, hasta hoy.
    """
    hoy = hoy_club()
    liqs = db.scalars(select(Liquidacion).where(Liquidacion.estado != EstadoLiquidacion.ANULADA)
                      .order_by(Liquidacion.fecha_hasta)).unique().all()
    salida: list[Periodo] = []
    hasta_anterior: date | None = None
    for liq in liqs:
        desde = hasta_anterior + timedelta(days=1) if hasta_anterior else liq.fecha_desde
        salida.append(Periodo(f"{liq.periodo:%Y-%m}", desde, liq.fecha_hasta, liq.estado.value, liq.id))
        hasta_anterior = liq.fecha_hasta
    if hasta_anterior is None:
        primero = db.scalar(select(func.min(_dia(Cobro.fecha_hora))))
        salida.append(Periodo(f"{hoy:%Y-%m}", primero or hoy.replace(day=1), hoy, "EN_CURSO", None))
    elif hasta_anterior < hoy:
        salida.append(Periodo(_mes_siguiente(salida[-1].clave), hasta_anterior + timedelta(days=1), hoy,
                              "EN_CURSO", None))
    return salida


AGRUPACIONES = ("cierre", "mes", "total")
MAX_DIAS_PERIODOS = 1100   # hasta unos tres años en los cuadros por período


def _fin_de_mes(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def periodos_en_rango(db: Session, desde: date, hasta: date, agrupar: str = "cierre") -> list[Periodo]:
    """Columnas de los cuadros por período entre dos fechas, recortadas al rango elegido.

    - cierre: los períodos de cierre que tocan el rango (el primero y el último se estiran hasta los bordes, así
      no queda afuera ningún cobro del rango);
    - mes: meses calendario;
    - total: una sola columna con todo el rango.
    """
    if desde > hasta:
        raise ReglaNegocioError("La fecha «desde» no puede ser posterior a la fecha «hasta»")
    if (hasta - desde).days > MAX_DIAS_PERIODOS:
        raise ReglaNegocioError("Elegí un rango de hasta tres años")
    if agrupar not in AGRUPACIONES:
        raise ReglaNegocioError("Agrupación inválida")
    if agrupar == "total":
        return [Periodo("total", desde, hasta, "RANGO", None)]
    if agrupar == "mes":
        salida, d = [], desde
        while d <= hasta:
            fin = min(_fin_de_mes(d), hasta)
            salida.append(Periodo(f"{d:%Y-%m}", d, fin, "MES", None))
            d = fin + timedelta(days=1)
        return salida
    elegidos = [Periodo(p.clave, max(p.desde, desde), min(p.hasta, hasta), p.estado, p.liquidacion_id)
                for p in periodos_de_cierre(db) if p.desde <= hasta and p.hasta >= desde]
    if not elegidos:
        # Rango anterior al primer período o posterior a hoy: una sola columna
        return [Periodo("total", desde, hasta, "RANGO", None)]
    elegidos[0].desde = desde
    elegidos[-1].hasta = hasta
    return elegidos


def _ubicar(periodos: list[Periodo], dia: date) -> int | None:
    for i, p in enumerate(periodos):
        if p.desde <= dia <= p.hasta:
            return i
    return None


def _periodo_out(p: Periodo) -> dict:
    return {"clave": p.clave, "desde": p.desde, "hasta": p.hasta, "estado": p.estado}


# ---------------------------------------------------------------- 1. seguros para la aseguradora (RF-14)

def seguros(db: Session, desde: date, hasta: date) -> list[dict]:
    """Socios que quedaron asegurados entre dos fechas: pagaron completo el pago único o la 1ª cuota del seguro.

    La fecha es la del último cobro vigente de ese cargo (el que lo dejó pagado).
    """
    _validar_rango(desde, hasta)
    ultimos = (select(CobroCargo.cargo_id, func.max(Cobro.fecha_hora).label("ultimo"),
                      func.max(Cobro.id).label("cobro_id"))
               .join(Cobro, Cobro.id == CobroCargo.cobro_id)
               .where(Cobro.estado == EstadoCobro.VIGENTE)
               .group_by(CobroCargo.cargo_id).subquery())
    fecha = _dia(ultimos.c.ultimo)
    filas = db.execute(
        select(Cargo.socio_id, fecha, ultimos.c.cobro_id, Cargo.monto_total)
        .join(ultimos, ultimos.c.cargo_id == Cargo.id)
        .join(Producto, Producto.id == Cargo.producto_id)
        .where(Producto.tipo == TipoProducto.SEGURO, Cargo.estado == EstadoCargo.PAGADO,
               or_(Cargo.detalle.like("%único%"), Cargo.detalle.like("%cuota 1/%")),
               fecha >= desde, fecha <= hasta)).all()
    socios = {s.id: s for s in db.scalars(select(Socio).where(Socio.id.in_([f[0] for f in filas]))).unique()}
    estados = svc_socios._seguros(db, list(socios))
    salida = []
    for socio_id, dia, cobro_id, monto in filas:
        s = socios[socio_id]
        pagadas, cuotas = estados[socio_id]
        en_cuotas = s.modalidad_seguro == ModalidadSeguro.CUOTAS and cuotas > 1
        salida.append({
            "fecha": dia, "socio_id": s.id, "apellido": s.persona.apellido, "nombre": s.persona.nombre,
            "dni": s.persona.dni, "fecha_nacimiento": s.persona.fecha_nacimiento, "genero": s.persona.genero,
            "categoria": s.categoria.nombre, "categoria_orden": s.categoria.anio_referencia,
            "modalidad": "En cuotas" if en_cuotas else "Pago único",
            "estado_seguro": "Completo" if pagadas >= cuotas else f"{pagadas} de {cuotas} cuotas",
            "comprobante": f"0001-{cobro_id:08d}", "monto": monto})
    return sorted(salida, key=lambda f: (f["fecha"], svc_socios._sin_tildes(f["apellido"].lower()),
                                         svc_socios._sin_tildes(f["nombre"].lower())))


# ---------------------------------------------------------------- 2. deudores (RN-28)

def corte_deuda(hoy: date | None = None) -> str:
    """Último mes cuya cuota ya cuenta como deuda: el actual desde el día 16, si no el anterior."""
    hoy = hoy or hoy_club()
    return f"{hoy:%Y-%m}" if hoy.day > DIA_CORTE else _mes_anterior(hoy)


def deudores(db: Session, categoria_id: int | None = None, minimo_cuotas: int = 0) -> dict:
    """Socios activos con deuda: cuotas pendientes o parciales hasta el corte y el seguro impago.

    minimo_cuotas = 0: cualquier deuda (aunque sea solo el seguro); n: los que deben n cuotas o más.
    """
    corte = corte_deuda()
    q = (select(Cargo).options(selectinload(Cargo.aplicaciones))
         .join(Socio, Socio.id == Cargo.socio_id).join(Producto, Producto.id == Cargo.producto_id)
         .where(Socio.activo, Cargo.estado.in_([EstadoCargo.PENDIENTE, EstadoCargo.PARCIAL]),
                or_(Producto.tipo == TipoProducto.SEGURO, Cargo.periodo <= corte)))
    if categoria_id:
        q = q.where(Socio.categoria_id == categoria_id)
    por_socio: dict[int, list[Cargo]] = defaultdict(list)
    for c in db.scalars(q).unique():
        por_socio[c.socio_id].append(c)
    socios = {s.id: s for s in db.scalars(select(Socio).where(Socio.id.in_(list(por_socio)))).unique()}
    filas = []
    for socio_id, cargos in por_socio.items():
        s = socios[socio_id]
        cuotas = sorted((c for c in cargos if c.periodo is not None), key=lambda c: c.periodo)
        deuda_cuotas = sum((c.saldo for c in cuotas), CERO)
        deuda_seguro = sum((c.saldo for c in cargos if c.periodo is None), CERO)
        if deuda_cuotas + deuda_seguro <= 0 or len(cuotas) < minimo_cuotas:
            continue
        filas.append({
            "socio_id": s.id, "apellido": s.persona.apellido, "nombre": s.persona.nombre, "dni": s.persona.dni,
            "categoria": s.categoria.nombre, "categoria_orden": s.categoria.anio_referencia,
            "adulto_nombre": s.adulto_nombre, "adulto_telefono": s.adulto_telefono or s.persona.telefono,
            "meses": [c.periodo for c in cuotas], "cantidad_cuotas": len(cuotas), "deuda_cuotas": deuda_cuotas,
            "deuda_seguro": deuda_seguro, "total": deuda_cuotas + deuda_seguro})
    filas.sort(key=lambda f: (f["categoria_orden"] or 0, f["categoria"],
                              svc_socios._sin_tildes(f["apellido"].lower()),
                              svc_socios._sin_tildes(f["nombre"].lower())))
    return {"corte": corte, "filas": filas}


# ---------------------------------------------------------------- 3. cuotas cobradas por período

def cuotas_por_periodo(db: Session, desde: date, hasta: date, agrupar: str = "cierre") -> dict:
    """Cuotas cobradas por categoría (la actual del socio) en cada período de cierre: cantidad e importe.

    Una cuota pagada en partes dentro del mismo período cuenta una vez; el importe es lo cobrado (con descuentos).
    """
    periodos = periodos_en_rango(db, desde, hasta, agrupar)
    dia = _dia(Cobro.fecha_hora)
    filas = db.execute(
        select(Socio.categoria_id, CobroCargo.cargo_id, dia, CobroCargo.monto_cobrado)
        .join(Cobro, Cobro.id == CobroCargo.cobro_id).join(Cargo, Cargo.id == CobroCargo.cargo_id)
        .join(Producto, Producto.id == Cargo.producto_id).join(Socio, Socio.id == Cargo.socio_id)
        .where(Cobro.estado == EstadoCobro.VIGENTE, Producto.tipo == TipoProducto.CUOTA,
               dia >= periodos[0].desde, dia <= periodos[-1].hasta)).all()
    cargos: dict[tuple[int, int], set[int]] = defaultdict(set)
    importes: dict[tuple[int, int], Decimal] = defaultdict(Decimal)
    for categoria_id, cargo_id, d, monto in filas:
        i = _ubicar(periodos, d)
        if i is None:
            continue
        cargos[(categoria_id, i)].add(cargo_id)
        importes[(categoria_id, i)] += monto
    categorias = db.scalars(select(Categoria).where(Categoria.id.in_({k[0] for k in cargos}))
                            .order_by(Categoria.anio_referencia, Categoria.nombre)).all()
    return {"periodos": [_periodo_out(p) for p in periodos],
            "filas": [{"categoria": c.nombre,
                       "valores": [{"cantidad": len(cargos.get((c.id, i), ())), "importe": importes.get((c.id, i), CERO)}
                                   for i in range(len(periodos))]} for c in categorias]}


# ---------------------------------------------------------------- 4. planilla por categoría

def planilla_categorias(db: Session, categoria_id: int | None = None, anio: int | None = None) -> list[dict]:
    """Socios activos por categoría con los 12 meses de la temporada (P pagó, D debe, A anulada, F a generar) y el
    estado del seguro. Es la planilla que se le entrega al profesor de cada categoría."""
    anio = anio or hoy_club().year
    socios = svc_socios.buscar(db, "", categoria_id=categoria_id, orden="categoria")
    if anio != date.today().year:
        temporadas = svc_socios._temporadas(db, [s["id"] for s in socios], anio)
        for s in socios:
            s["temporada"] = temporadas[s["id"]]
    profesores = profesores_por_categoria(db, hoy_club())
    ids_categoria = dict(db.execute(select(Categoria.nombre, Categoria.id)).all())
    return [{"socio_id": s["id"], "apellido": s["apellido"], "nombre": s["nombre"], "dni": s["dni"],
             "categoria": s["categoria"], "profesores": profesores.get(ids_categoria[s["categoria"]], []),
             "temporada": s["temporada"], "seguro_pagadas": s["seguro_pagadas"], "seguro_cuotas": s["seguro_cuotas"],
             "deuda": s["deuda"]} for s in socios]


# ---------------------------------------------------------------- 5. histórico de liquidaciones

def historico_liquidaciones(db: Session, desde: date, hasta: date) -> dict:
    """Liquidaciones CERRADAS cuyo día de cierre cae entre dos fechas: lo liquidado por categoría en cada una, los
    adelantos descontados (en total y por profesor) y el neto pagado."""
    if desde > hasta:
        raise ReglaNegocioError("La fecha «desde» no puede ser posterior a la fecha «hasta»")
    liqs = db.scalars(select(Liquidacion).where(Liquidacion.estado == EstadoLiquidacion.CERRADA,
                                                Liquidacion.fecha_hasta >= desde, Liquidacion.fecha_hasta <= hasta)
                      .order_by(Liquidacion.fecha_hasta)).unique().all()
    valores: dict[int, list[dict]] = {}
    nombres: dict[int, tuple] = {}
    por_profesor: dict[str, list[dict]] = {}
    resumen = []
    for i, liq in enumerate(liqs):
        for d in liq.detalles:
            nombres[d.categoria_id] = (d.categoria.anio_referencia or 0, d.categoria.nombre)
            v = valores.setdefault(d.categoria_id, [{"cantidad": 0, "importe": CERO} for _ in liqs])[i]
            v["cantidad"] += d.cantidad_cuotas
            v["importe"] += d.importe
        descontados = svc_caja.adelantos_descontados(db, liq.id)
        for a in descontados:
            nombre = a.profesor.persona.nombre_completo if a.profesor else "Sin profesor"
            v = por_profesor.setdefault(nombre, [{"cantidad": 0, "importe": CERO} for _ in liqs])[i]
            v["cantidad"] += 1
            v["importe"] += a.monto
        adelantos = sum((a.monto for a in descontados), CERO)
        resumen.append({"id": liq.id, "clave": f"{liq.periodo:%Y-%m}", "desde": liq.fecha_desde,
                        "hasta": liq.fecha_hasta, "total": liq.total, "adelantos": adelantos,
                        "neto": liq.total - adelantos})
    return {"liquidaciones": resumen,
            "filas": [{"categoria": nombres[cid][1], "valores": valores[cid]}
                      for cid in sorted(valores, key=lambda c: nombres[c])],
            # Adelantos descontados a cada profesor en cada liquidación (cantidad e importe)
            "adelantos": [{"profesor": nombre, "valores": por_profesor[nombre]}
                          for nombre in sorted(por_profesor, key=lambda n: svc_socios._sin_tildes(n.lower()))]}


# ---------------------------------------------------------------- 6. resumen de caja

def resumen_caja(db: Session, desde: date, hasta: date) -> list[dict]:
    """Un renglón por día con caja o con movimientos: fondo, ingresos en efectivo, egresos, saldo y arqueo.

    La diferencia es la actual (contado − saldo de hoy): si cambió algo después del cierre, se marca.
    """
    _validar_rango(desde, hasta)
    dia_cobro = _dia(Cobro.fecha_hora)
    por_medio = db.execute(
        select(dia_cobro, MetodoPago.es_efectivo, func.sum(CobroMetodoPago.monto))
        .join(Cobro, Cobro.id == CobroMetodoPago.cobro_id).join(MetodoPago, MetodoPago.id == CobroMetodoPago.metodo_pago_id)
        .where(Cobro.estado == EstadoCobro.VIGENTE, dia_cobro >= desde, dia_cobro <= hasta)
        .group_by(dia_cobro, MetodoPago.es_efectivo)).all()
    dia_egreso = _dia(MovimientoCaja.fecha_hora)
    egresos = dict(db.execute(
        select(dia_egreso, func.sum(MovimientoCaja.monto))
        .where(MovimientoCaja.estado == EstadoMovimiento.VIGENTE, dia_egreso >= desde, dia_egreso <= hasta)
        .group_by(dia_egreso)).all())
    cajas = {c.fecha: c for c in db.scalars(select(Caja).where(Caja.fecha >= desde, Caja.fecha <= hasta)).unique()}
    efectivo: dict[date, Decimal] = defaultdict(Decimal)
    otros: dict[date, Decimal] = defaultdict(Decimal)
    for d, es_efectivo, monto in por_medio:
        (efectivo if es_efectivo else otros)[d] += monto
    salida = []
    for d in sorted(set(cajas) | set(efectivo) | set(otros) | set(egresos)):
        caja = cajas.get(d)
        fondo = caja.fondo_inicial if caja else CERO
        saldo = fondo + efectivo[d] - egresos.get(d, CERO)
        cerrada = caja is not None and caja.estado == EstadoCaja.CERRADA
        diferencia = caja.efectivo_contado - saldo if cerrada else None
        salida.append({
            "fecha": d, "estado": caja.estado.value if caja else "SIN_ABRIR", "fondo_inicial": fondo,
            "ingresos": efectivo[d], "otros_medios": otros[d], "egresos": egresos.get(d, CERO), "saldo": saldo,
            "efectivo_contado": caja.efectivo_contado if cerrada else None, "diferencia": diferencia,
            "cambio_despues_del_cierre": cerrada and diferencia != caja.diferencia,
            "observacion": caja.observacion if caja else None})
    return salida


# ---------------------------------------------------------------- 7. egresos por concepto

def egresos(db: Session, desde: date, hasta: date, concepto: ConceptoEgreso | None = None,
            incluir_anulados: bool = False) -> list[dict]:
    _validar_rango(desde, hasta)
    dia = _dia(MovimientoCaja.fecha_hora)
    q = select(MovimientoCaja).where(dia >= desde, dia <= hasta)
    if concepto is not None:
        q = q.where(MovimientoCaja.concepto == concepto)
    if not incluir_anulados:
        q = q.where(MovimientoCaja.estado == EstadoMovimiento.VIGENTE)
    movs = db.scalars(q.order_by(MovimientoCaja.fecha_hora, MovimientoCaja.id)).unique().all()
    periodos = {l.id: f"{l.periodo:%m/%Y}" for l in db.scalars(select(Liquidacion).where(
        Liquidacion.id.in_({m.liquidacion_id for m in movs if m.liquidacion_id})))}
    return [{"id": m.id, "fecha_hora": m.fecha_hora, "concepto": m.concepto.value,
             "concepto_texto": svc_caja.CONCEPTOS[m.concepto], "persona": svc_caja._persona_egreso(m),
             "detalle": m.detalle, "monto": m.monto, "estado": m.estado.value, "motivo_anulacion": m.motivo_anulacion,
             "usuario": svc_caja._nombre(m.usuario), "liquidacion": periodos.get(m.liquidacion_id)} for m in movs]


# ---------------------------------------------------------------- 8. ingresos por forma de pago

def ingresos_por_periodo(db: Session, desde: date, hasta: date, agrupar: str = "cierre") -> dict:
    """Por período de cierre: lo cobrado en cuotas y en seguros, y lo mismo según la forma de pago.

    Son dos cortes del mismo total (un cobro puede pagarse con varios medios y cancelar cuotas y seguros a la vez).
    """
    periodos = periodos_en_rango(db, desde, hasta, agrupar)
    dia = _dia(Cobro.fecha_hora)
    rango = (Cobro.estado == EstadoCobro.VIGENTE, dia >= periodos[0].desde, dia <= periodos[-1].hasta)
    lineas = db.execute(select(dia, Producto.tipo, func.sum(CobroCargo.monto_cobrado))
                        .join(Cobro, Cobro.id == CobroCargo.cobro_id).join(Cargo, Cargo.id == CobroCargo.cargo_id)
                        .join(Producto, Producto.id == Cargo.producto_id).where(*rango)
                        .group_by(dia, Producto.tipo)).all()
    pagos = db.execute(select(dia, MetodoPago.nombre, func.sum(CobroMetodoPago.monto))
                       .join(Cobro, Cobro.id == CobroMetodoPago.cobro_id)
                       .join(MetodoPago, MetodoPago.id == CobroMetodoPago.metodo_pago_id).where(*rango)
                       .group_by(dia, MetodoPago.nombre)).all()
    metodos = [m.nombre for m in db.scalars(select(MetodoPago).order_by(MetodoPago.es_efectivo.desc(), MetodoPago.id))]
    filas = [{**_periodo_out(p), "cuotas": CERO, "seguros": CERO, "metodos": {m: CERO for m in metodos},
              "total": CERO} for p in periodos]
    for d, tipo, monto in lineas:
        i = _ubicar(periodos, d)
        if i is not None:
            filas[i]["cuotas" if tipo == TipoProducto.CUOTA else "seguros"] += monto
    for d, metodo, monto in pagos:
        i = _ubicar(periodos, d)
        if i is not None:
            filas[i]["metodos"][metodo] = filas[i]["metodos"].get(metodo, CERO) + monto
            filas[i]["total"] += monto
    return {"metodos": metodos, "filas": [{**f, "metodos": [f["metodos"][m] for m in metodos]} for f in filas]}
