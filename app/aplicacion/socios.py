"""Casos de uso de SOCIOS: alta (con cargos iniciales), búsqueda, modificación, baja y estado de cuenta."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.dominio.errores import NoEncontradoError, ReglaNegocioError
from app.dominio import Arancel, Cargo, Categoria, Cobro, EstadoCargo, Persona, Producto, Socio, TipoProducto, Usuario
from app.aplicacion.dto import SocioActualizar, SocioCrear
from app.aplicacion import cargos as svc_cargos

CAMPOS_PERSONA = ("dni", "nombre", "apellido", "fecha_nacimiento", "genero", "telefono", "direccion", "email")


_CON_TILDE, _SIN_TILDE = "áéíóúüàèìòù", "aeiouuaeiou"


def _sin_tildes(texto: str) -> str:
    return texto.translate(str.maketrans(_CON_TILDE, _SIN_TILDE))


def _normalizada(columna):
    return func.translate(func.lower(columna), _CON_TILDE, _SIN_TILDE)


def obtener(db: Session, socio_id: int) -> Socio:
    socio = db.get(Socio, socio_id)
    if socio is None:
        raise NoEncontradoError("Socio inexistente")
    return socio


def _validar_catalogos(db: Session, categoria_id: int, arancel_id: int) -> None:
    if db.get(Categoria, categoria_id) is None:
        raise ReglaNegocioError("Categoría inexistente")
    arancel = db.get(Arancel, arancel_id)
    if arancel is None or not arancel.activo:
        raise ReglaNegocioError("Arancel inexistente o inactivo")


def crear(db: Session, datos: SocioCrear) -> Socio:
    _validar_catalogos(db, datos.categoria_id, datos.arancel_id)
    persona = db.scalar(select(Persona).where(Persona.dni == datos.dni))
    if persona is not None and persona.socio is not None:
        raise ReglaNegocioError(f"Ya existe un socio con DNI {datos.dni} (Nº {persona.socio.numero_socio})", 409)
    if persona is None:  # una persona puede existir ya como usuario o profesor
        persona = Persona(**{c: getattr(datos, c) for c in CAMPOS_PERSONA})
        db.add(persona)
        db.flush()
    numero = (db.scalar(select(func.max(Socio.numero_socio))) or 0) + 1
    socio = Socio(id=persona.id, numero_socio=numero, fecha_ingreso=datos.fecha_ingreso or date.today(),
                  categoria_id=datos.categoria_id, arancel_id=datos.arancel_id,
                  modalidad_seguro=datos.modalidad_seguro, adulto_nombre=datos.adulto_nombre,
                  adulto_telefono=datos.adulto_telefono)
    db.add(socio)
    db.flush()
    db.refresh(socio)
    svc_cargos.generar_cargos_alta(db, socio)
    db.commit()
    return socio


def actualizar(db: Session, socio_id: int, datos: SocioActualizar, usuario: Usuario) -> Socio:
    socio = obtener(db, socio_id)
    _validar_catalogos(db, datos.categoria_id, datos.arancel_id)
    otro = db.scalar(select(Persona).where(Persona.dni == datos.dni, Persona.id != socio.id))
    if otro is not None:
        raise ReglaNegocioError(f"El DNI {datos.dni} ya pertenece a otra persona", 409)
    for c in CAMPOS_PERSONA:
        setattr(socio.persona, c, getattr(datos, c))
    socio.categoria_id = datos.categoria_id
    svc_cargos.cambiar_arancel(db, socio, datos.arancel_id, usuario)
    socio.adulto_nombre = datos.adulto_nombre
    socio.adulto_telefono = datos.adulto_telefono
    if datos.modalidad_seguro is not None:
        svc_cargos.cambiar_modalidad_seguro(db, socio, datos.modalidad_seguro, usuario)
    if datos.fecha_ingreso is not None:
        svc_cargos.cambiar_fecha_ingreso(db, socio, datos.fecha_ingreso, usuario)
    db.commit()
    db.refresh(socio)
    return socio


def dar_de_baja(db: Session, socio_id: int) -> Socio:
    """Baja lógica: se conserva todo el historial."""
    socio = obtener(db, socio_id)
    socio.activo = False
    socio.fecha_baja = date.today()
    db.commit()
    return socio


def reactivar(db: Session, socio_id: int) -> Socio:
    socio = obtener(db, socio_id)
    socio.activo = True
    socio.fecha_baja = None
    db.commit()
    return socio


def _temporadas(db: Session, socio_ids: list[int], anio: int) -> dict[int, str]:
    """Para cada socio, 12 letras: P pagado, D debe (pendiente/parcial), A anulado, F a generar."""
    letras = {sid: ["F"] * 12 for sid in socio_ids}
    if not socio_ids:
        return {}
    filas = db.execute(
        select(Cargo.socio_id, Cargo.periodo, Cargo.estado)
        .join(Producto, Producto.id == Cargo.producto_id)
        .where(Cargo.socio_id.in_(socio_ids), Producto.tipo == TipoProducto.CUOTA,
               Cargo.periodo.like(f"{anio}-%"))
    ).all()
    mapa = {EstadoCargo.PAGADO: "P", EstadoCargo.PENDIENTE: "D", EstadoCargo.PARCIAL: "D",
            EstadoCargo.ANULADO: "A"}
    for sid, periodo, estado in filas:
        i = int(periodo[5:7]) - 1
        # Una cuota anulada no tapa a la que la reemplazó en el mismo período
        if estado == EstadoCargo.ANULADO and letras[sid][i] != "F":
            continue
        letras[sid][i] = mapa[estado]
    return {sid: "".join(v) for sid, v in letras.items()}


def _seguros(db: Session, socio_ids: list[int]) -> dict[int, tuple[int, int]]:
    """Para cada socio: (cargos del seguro pagados, cargos del seguro vigentes). (0, n) = sin seguro."""
    salida: dict[int, list[int]] = {sid: [0, 0] for sid in socio_ids}
    if not socio_ids:
        return {}
    filas = db.execute(
        select(Cargo.socio_id, Cargo.estado).join(Producto, Producto.id == Cargo.producto_id)
        .where(Cargo.socio_id.in_(socio_ids), Producto.tipo == TipoProducto.SEGURO,
               Cargo.estado != EstadoCargo.ANULADO)).all()
    for sid, estado in filas:
        salida[sid][1] += 1
        salida[sid][0] += estado == EstadoCargo.PAGADO
    return {sid: (v[0], v[1]) for sid, v in salida.items()}


def _deudas(db: Session, socio_ids: list[int]) -> dict[int, Decimal]:
    deudas: dict[int, Decimal] = defaultdict(Decimal)
    if not socio_ids:
        return deudas
    cargos = db.scalars(select(Cargo).options(selectinload(Cargo.aplicaciones))
                        .where(Cargo.socio_id.in_(socio_ids),
                               Cargo.estado.in_([EstadoCargo.PENDIENTE, EstadoCargo.PARCIAL]))).unique()
    for c in cargos:
        deudas[c.socio_id] += c.saldo
    return deudas


ORDENES = ("apellido", "categoria", "numero")


def buscar(db: Session, q: str, solo_activos: bool = True, con_deuda: bool = False,
           categoria_id: int | None = None, limite: int | None = None, orden: str = "apellido") -> list[dict]:
    """Búsqueda incremental: por DNI si se escriben números, si no por apellido/nombre.

    Sin `limite` devuelve todos los que coinciden. El filtro de deuda va en la consulta, así revisa a todos.
    """
    q = " ".join(q.split())
    consulta = select(Socio).join(Persona, Persona.id == Socio.id)
    if q:
        if q.replace(".", "").isdigit():
            consulta = consulta.where(Persona.dni.startswith(q.replace(".", "")))
        else:
            # Sin distinguir mayúsculas ni tildes: "perez" encuentra a "Pérez"
            patron = f"{_sin_tildes(q.lower())}%"
            completo = func.concat(Persona.apellido, " ", Persona.nombre)
            consulta = consulta.where(or_(_normalizada(Persona.apellido).like(patron),
                                          _normalizada(completo).like(patron),
                                          _normalizada(Persona.nombre).like(patron)))
    if solo_activos:
        consulta = consulta.where(Socio.activo)
    if categoria_id:
        consulta = consulta.where(Socio.categoria_id == categoria_id)
    if con_deuda:
        consulta = consulta.where(Socio.id.in_(
            select(Cargo.socio_id).where(Cargo.estado.in_([EstadoCargo.PENDIENTE, EstadoCargo.PARCIAL]))))
    # Sin tildes ni mayúsculas: si no, "Álvarez" queda después de la Z
    alfabetico = (_normalizada(Persona.apellido), _normalizada(Persona.nombre), Socio.id)
    if orden == "categoria":
        consulta = consulta.join(Categoria, Categoria.id == Socio.categoria_id).order_by(
            Categoria.anio_referencia, *alfabetico)
    elif orden == "numero":
        consulta = consulta.order_by(Socio.numero_socio)
    else:
        consulta = consulta.order_by(*alfabetico)
    socios = list(db.scalars(consulta.limit(limite)).unique())
    ids = [s.id for s in socios]
    temporadas = _temporadas(db, ids, date.today().year)
    deudas = _deudas(db, ids)
    seguros = _seguros(db, ids)
    salida = []
    for s in socios:
        salida.append({"id": s.id, "numero_socio": s.numero_socio, "dni": s.persona.dni,
                       "nombre": s.persona.nombre, "apellido": s.persona.apellido,
                       "categoria": s.categoria.nombre, "arancel": s.arancel.nombre, "activo": s.activo,
                       "deuda": deudas[s.id], "temporada": temporadas[s.id],
                       "seguro_pagadas": seguros[s.id][0], "seguro_cuotas": seguros[s.id][1]})
    return salida


def estado_cuenta(db: Session, socio_id: int, anio: int | None = None) -> dict:
    socio = obtener(db, socio_id)
    anio = anio or date.today().year
    cargos = list(db.scalars(select(Cargo).options(selectinload(Cargo.aplicaciones))
                             .where(Cargo.socio_id == socio.id)
                             .order_by(Cargo.periodo.nulls_first(), Cargo.id)).unique())
    pendientes = [c for c in cargos if c.estado in (EstadoCargo.PENDIENTE, EstadoCargo.PARCIAL)]
    cobros = db.scalars(select(Cobro).where(Cobro.socio_id == socio.id)
                        .order_by(Cobro.fecha_hora.desc()).limit(15)).unique()
    seguro = _seguros(db, [socio.id])[socio.id]
    return {
        "socio": socio,
        "anio": anio,
        "seguro_pagadas": seguro[0],
        "seguro_cuotas": seguro[1],
        "temporada": _temporadas(db, [socio.id], anio)[socio.id],
        "deuda": sum((c.saldo for c in pendientes), Decimal(0)),
        "pendientes": pendientes,
        "cargos": cargos,
        "cobros": [{"id": c.id, "fecha_hora": c.fecha_hora, "monto_total": c.monto_total,
                    "conceptos": " + ".join(_concepto_corto(x.cargo.detalle) for x in c.lineas),
                    "estado": c.estado.value, "usuario": c.usuario.persona.nombre_completo} for c in cobros],
    }


def _concepto_corto(detalle: str) -> str:
    """«Cuota social · Noviembre 2026» → «Cuota Nov 2026»; «Seguro anual · cuota 1/2» → «Seguro 1/2»."""
    if detalle.startswith("Cuota social · "):
        mes, anio = detalle.removeprefix("Cuota social · ").split()
        return f"Cuota {mes[:3]} {anio}"
    if detalle.startswith("Seguro"):
        return "Seguro " + ("único" if "único" in detalle else detalle.rsplit(" ", 1)[-1])
    return detalle
