"""Casos de uso de los CARGOS (deudas): generación al alta, cuotas mensuales, seguro y anulación."""
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dominio import Cargo, EstadoCargo, ModalidadSeguro, Producto, Socio, TipoProducto, Usuario
from app.dominio.errores import NoEncontradoError, ReglaNegocioError

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]


def periodo_de(fecha: date) -> str:
    return f"{fecha.year}-{fecha.month:02d}"


def periodos_entre(desde: date, hasta: date) -> list[str]:
    """Períodos AAAA-MM desde el mes de `desde` hasta el de `hasta`, inclusive."""
    anio, mes = desde.year, desde.month
    salida = []
    while (anio, mes) <= (hasta.year, hasta.month):
        salida.append(f"{anio}-{mes:02d}")
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return salida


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
    """Genera la cuota social del período (mensual, adelantada o para reponer una anulada).

    Nunca duplica una cuota vigente: si el período ya tiene una cuota no anulada, la devuelve. Si la única
    cuota del período fue anulada, genera una nueva (la anulada queda registrada).
    Devuelve (cargo, creado). El monto surge del arancel del socio (montos fijos).
    Con arancel de monto 0 (beca) el cargo nace PAGADO: no hay nada que cobrar.
    """
    prod = producto_activo(db, TipoProducto.CUOTA)
    existente = db.scalar(select(Cargo).where(Cargo.socio_id == socio.id, Cargo.producto_id == prod.id,
                                              Cargo.periodo == periodo, Cargo.estado != EstadoCargo.ANULADO))
    if existente is not None:
        return existente, False
    monto = socio.arancel.monto
    cargo = Cargo(socio_id=socio.id, producto_id=prod.id, periodo=periodo,
                  detalle=f"Cuota social · {nombre_periodo(periodo)}", monto_total=monto,
                  estado=EstadoCargo.PAGADO if monto == 0 else EstadoCargo.PENDIENTE, arancel_id=socio.arancel_id)
    db.add(cargo)
    db.flush()
    return cargo, True


def generar_seguro(db: Session, socio: Socio) -> list[Cargo]:
    """Cargos del seguro según la modalidad del socio: pago único o en cuotas."""
    seguro = producto_activo(db, TipoProducto.SEGURO)
    cargos: list[Cargo] = []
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
    return cargos


def generar_cargos_alta(db: Session, socio: Socio) -> list[Cargo]:
    """RN-01: al alta se generan el seguro y las cuotas desde el mes de ingreso hasta el mes actual.

    Si la fecha de ingreso es futura, se genera solo la cuota de ese mes.
    """
    cargos = generar_seguro(db, socio)
    hasta = max(socio.fecha_ingreso, date.today())
    for periodo in periodos_entre(socio.fecha_ingreso, hasta):
        cuota, _ = generar_cuota(db, socio, periodo)
        cargos.append(cuota)
    return cargos


def cambiar_modalidad_seguro(db: Session, socio: Socio, nueva: ModalidadSeguro, usuario: Usuario) -> None:
    """Cambia pago único ↔ cuotas: anula los cargos del seguro vigentes y genera los nuevos.

    Solo es posible si el seguro todavía no tiene pagos.
    """
    if socio.modalidad_seguro == nueva:
        return
    seguros = db.scalars(select(Cargo).join(Producto, Producto.id == Cargo.producto_id).where(
        Cargo.socio_id == socio.id, Producto.tipo == TipoProducto.SEGURO,
        Cargo.estado != EstadoCargo.ANULADO)).unique().all()
    if any(c.estado != EstadoCargo.PENDIENTE for c in seguros):
        raise ReglaNegocioError("No se puede cambiar la modalidad del seguro porque ya tiene pagos. "
                                "Si fue un error, primero anulá el cobro.", 409)
    for c in seguros:
        _anular(c, f"Cambio de modalidad del seguro a {'cuotas' if nueva == ModalidadSeguro.CUOTAS else 'pago único'}",
                usuario)
    socio.modalidad_seguro = nueva
    db.flush()
    generar_seguro(db, socio)


def cambiar_arancel(db: Session, socio: Socio, nuevo_arancel_id: int, usuario: Usuario) -> int:
    """Regla 9: al cambiar el arancel, las cuotas PENDIENTES se anulan y se regeneran con el arancel nuevo.

    Las PARCIALES y PAGADAS no se tocan. Devuelve cuántas cuotas se regeneraron.
    """
    if socio.arancel_id == nuevo_arancel_id:
        return 0
    pendientes = db.scalars(select(Cargo).join(Producto, Producto.id == Cargo.producto_id).where(
        Cargo.socio_id == socio.id, Producto.tipo == TipoProducto.CUOTA,
        Cargo.estado == EstadoCargo.PENDIENTE).order_by(Cargo.periodo)).unique().all()
    for c in pendientes:
        _anular(c, "Cambio de arancel", usuario)
    socio.arancel_id = nuevo_arancel_id
    db.flush()          # la sesión no hace autoflush: generar_cuota tiene que ver las cuotas ya anuladas
    db.refresh(socio)   # recarga socio.arancel: generar_cuota toma su monto
    for c in pendientes:
        generar_cuota(db, socio, c.periodo)
    return len(pendientes)


def cambiar_fecha_ingreso(db: Session, socio: Socio, nueva: date, usuario: Usuario) -> tuple[int, int]:
    """Corrige la fecha de ingreso. Devuelve (cuotas generadas, cuotas anuladas).

    Hacia atrás: genera las cuotas de los meses que faltaban, desde el mes nuevo hasta el anterior al ingreso que
    tenía (no repone las que fueron anuladas a propósito). Hacia adelante: anula, con motivo, las cuotas PENDIENTES
    de los meses anteriores al nuevo; las que tienen pagos no se tocan.
    """
    anterior = socio.fecha_ingreso
    if nueva == anterior:
        return 0, 0
    socio.fecha_ingreso = nueva
    nuevo_p, viejo_p = periodo_de(nueva), periodo_de(anterior)
    if nuevo_p == viejo_p:
        return 0, 0
    prod = producto_activo(db, TipoProducto.CUOTA)
    cuotas = db.scalars(select(Cargo).where(Cargo.socio_id == socio.id, Cargo.producto_id == prod.id)).unique().all()
    existentes = {c.periodo for c in cuotas}
    generadas = anuladas = 0
    if nuevo_p < viejo_p:
        for periodo in periodos_entre(nueva, anterior):
            if periodo != viejo_p and periodo not in existentes:
                generar_cuota(db, socio, periodo)
                generadas += 1
    else:
        for c in cuotas:
            if c.periodo < nuevo_p and c.estado == EstadoCargo.PENDIENTE:
                _anular(c, f"Cambio de la fecha de ingreso al {nueva:%d/%m/%Y}", usuario)
                anuladas += 1
        db.flush()
        if nuevo_p not in existentes:  # ingreso futuro: como en el alta, se genera la cuota de ese mes
            generar_cuota(db, socio, nuevo_p)
            generadas += 1
    return generadas, anuladas


def generar_cuotas_mensuales(db: Session, periodo: str) -> tuple[int, int]:
    """Genera la cuota del período para todos los socios activos. Devuelve (creadas, ya existentes)."""
    creadas = existentes = 0
    for socio in db.scalars(select(Socio).where(Socio.activo)).unique():
        _, creado = generar_cuota(db, socio, periodo)
        creadas += creado
        existentes += not creado
    db.commit()
    return creadas, existentes


def regenerar_con_monto(db: Session, cargo: Cargo, monto: Decimal, motivo: str, usuario: Usuario) -> Cargo:
    """Anula un cargo PENDIENTE y genera uno igual con otro monto (cambio de precios). Con monto 0, nace PAGADO."""
    _anular(cargo, motivo, usuario)
    db.flush()  # el índice uq_cuota_vigente exige que la cuota anterior ya figure anulada
    nuevo = Cargo(socio_id=cargo.socio_id, producto_id=cargo.producto_id, periodo=cargo.periodo,
                  detalle=cargo.detalle, monto_total=monto, arancel_id=cargo.arancel_id,
                  estado=EstadoCargo.PAGADO if monto == 0 else EstadoCargo.PENDIENTE)
    db.add(nuevo)
    db.flush()
    return nuevo


def _anular(cargo: Cargo, motivo: str, usuario: Usuario) -> None:
    cargo.estado = EstadoCargo.ANULADO
    cargo.motivo_anulacion = motivo.strip()
    cargo.fecha_anulacion = datetime.now(UTC)
    cargo.anulado_por = usuario.id


def anular_cargo(db: Session, cargo_id: int, motivo: str, usuario: Usuario) -> Cargo:
    """RN-05: la anulación nunca borra el registro; deja motivo, fecha y responsable.

    Solo se anulan cargos PENDIENTES: uno con pagos aplicados requiere anular primero el cobro.
    """
    cargo = db.get(Cargo, cargo_id)
    if cargo is None:
        raise NoEncontradoError("Cargo inexistente")
    if cargo.estado != EstadoCargo.PENDIENTE:
        raise ReglaNegocioError(f"No se puede anular un cargo en estado {cargo.estado.value}", 409)
    _anular(cargo, motivo, usuario)
    db.commit()
    return cargo
