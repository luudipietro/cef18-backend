"""Datos de PRUEBA que se pueden cargar y borrar sin tocar los datos reales.

Uso:
    python -m app.infraestructura.datos_prueba cargar
    python -m app.infraestructura.datos_prueba borrar

Carga 24 socios ficticios con distintas situaciones de pago. Requiere los catálogos cargados y un
administrador activo. Los socios de prueba se reconocen por DOS marcas a la vez: DNI 999000xx y dirección
«DATO DE PRUEBA». `borrar` solo elimina a quienes tengan las dos.
"""
import sys
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.aplicacion import cargos as svc_cargos
from app.aplicacion import cobros as svc_cobros
from app.aplicacion import socios as svc_socios
from app.aplicacion.dto import CobroIn, LineaCobroIn, PagoIn, SocioCrear
from app.dominio import (Arancel, Cargo, Categoria, Cobro, CobroCargo, CobroMetodoPago, Liquidacion, MetodoPago,
                         ModalidadSeguro, Persona, Profesor, Rol, Socio, TipoProducto, Usuario)
from app.infraestructura.db import SessionLocal

D = Decimal
MARCA = "DATO DE PRUEBA"
PREFIJO_DNI = "999000"

U, C = ModalidadSeguro.UNICO, ModalidadSeguro.CUOTAS

# (nombre, apellido, año de categoría, arancel, seguro, meses desde el ingreso, situación)
SOCIOS = [
    ("Tomás", "Alonso", 2012, "Completa", U, 4, "al_dia"),
    ("Julián", "Benítez", 2013, "Completa", C, 3, "al_dia"),
    ("Mateo", "Cabrera", 2014, "2 Hermanos", U, 3, "al_dia"),
    ("Lucas", "Cabrera", 2016, "2 Hermanos", U, 3, "debe_1"),
    ("Bruno", "Duarte", 2011, "3 Hermanos", C, 2, "seg_1_de_2"),
    ("Ian", "Duarte", 2013, "3 Hermanos", C, 2, "seg_1_de_2"),
    ("Thiago", "Duarte", 2017, "3 Hermanos", C, 2, "solo_seguro"),
    ("Santino", "Escobar", 2015, "Media Beca", U, 3, "al_dia"),
    ("Joaquín", "Ferreyra", 2010, "Beca", U, 3, "solo_seguro"),
    ("Bautista", "Giménez", 2012, "Completa", U, 3, "sin_pagos"),
    ("Felipe", "Herrera", 2014, "Completa", C, 1, "sin_pagos"),
    ("Agustín", "Ibáñez", 2016, "Completa", U, 4, "debe_2"),
    ("Facundo", "Juárez", 2018, "Completa", U, 3, "debe_3"),
    ("Ciro", "Ledesma", 2013, "Completa", U, 1, "parcial_seguro"),
    ("Lorenzo", "Medina", 2015, "Completa", U, 2, "parcial_cuota"),
    ("Valentino", "Navarro", 2011, "Completa", U, 2, "descuento"),
    ("Benjamín", "Ortiz", 2012, "Media Beca", C, 2, "descuento"),
    ("Lautaro", "Paz", 2014, "Completa", U, 1, "dos_metodos"),
    ("Franco", "Quiroga", 2017, "Completa", C, 2, "transferencia"),
    ("Ramiro", "Rojas", 2019, "Completa", U, 1, "debito"),
    ("Nicolás", "Sosa", 2010, "Completa", U, 2, "cobro_anulado"),
    ("Emiliano", "Toledo", 2013, "Completa", U, 3, "cuota_anulada"),
    ("Dante", "Vera", 2016, "Completa", U, 0, "al_dia"),
    ("Simón", "Zelaya", 2018, "Completa", C, 0, "solo_seguro"),
]


def socios_de_prueba(db: Session) -> list[int]:
    return list(db.scalars(select(Persona.id).join(Socio, Socio.id == Persona.id).where(
        Persona.dni.startswith(PREFIJO_DNI), Persona.direccion == MARCA)))


def _fecha_ingreso(meses_atras: int) -> date:
    hoy = date.today()
    mes = max(hoy.month - meses_atras, 1)  # siempre dentro del año en curso
    return date(hoy.year, mes, 1)


def _cobrar(db: Session, socio: Socio, usuario: Usuario, cargos: list[Cargo], metodos: list[MetodoPago],
            monto: Decimal | None = None, descuento: Decimal = D(0)) -> Cobro | None:
    """Un cobro por la lista de cargos. Con dos métodos, el total se divide en partes iguales."""
    if not cargos:
        return None
    lineas, total = [], D(0)
    for c in cargos:
        nominal = monto if monto is not None else c.saldo
        lineas.append(LineaCobroIn(cargo_id=c.id, monto_nominal=nominal, descuento_pct=descuento,
                                   motivo_descuento="Pago adelantado (prueba)" if descuento else None,
                                   autorizado_por=usuario.id if descuento else None))
        total += (nominal * (D(100) - descuento) / D(100)).quantize(D("0.01"))
    parte = (total / len(metodos)).quantize(D("0.01"))
    pagos = [PagoIn(metodo_pago_id=m.id, monto=parte) for m in metodos[:-1]]
    pagos.append(PagoIn(metodo_pago_id=metodos[-1].id, monto=total - parte * (len(metodos) - 1)))
    return svc_cobros.registrar_cobro(db, CobroIn(socio_id=socio.id, lineas=lineas, pagos=pagos,
                                                  observaciones=MARCA), usuario,
                                      exigir_caja=False)  # se fecha después en otro día


def _fechar(db: Session, cobro: Cobro | None, periodo: str) -> None:
    """Reparte los cobros en el tiempo: el día 10 del mes de la cuota, si ya pasó."""
    if cobro is None:
        return
    fecha = datetime(int(periodo[:4]), int(periodo[5:7]), 10, 14, 0, tzinfo=UTC)
    if fecha < datetime.now(UTC):
        cobro.fecha_hora = fecha
        db.commit()


def _aplicar(db: Session, socio: Socio, situacion: str, admin: Usuario, efectivo: MetodoPago,
             transferencia: MetodoPago, debito: MetodoPago) -> None:
    pendientes = svc_socios.estado_cuenta(db, socio.id)["pendientes"]
    seguros = [c for c in pendientes if c.producto.tipo == TipoProducto.SEGURO]
    cuotas = [c for c in pendientes if c.producto.tipo == TipoProducto.CUOTA]
    metodos = {"transferencia": [transferencia], "debito": [debito],
               "dos_metodos": [efectivo, transferencia]}.get(situacion, [efectivo])

    if situacion == "sin_pagos":
        return
    if situacion == "parcial_seguro":
        _cobrar(db, socio, admin, seguros[:1], metodos, monto=D(20000))
        return
    if situacion == "cuota_anulada" and len(cuotas) > 1:
        svc_cargos.anular_cargo(db, cuotas[1].id, "Lesión (prueba)", admin)
        cuotas.pop(1)
    if situacion == "seg_1_de_2":
        seguros = seguros[:1]

    ingreso = svc_cargos.periodo_de(socio.fecha_ingreso)
    if situacion == "dos_metodos":  # seguro y cuota en un mismo cobro
        _cobrar(db, socio, admin, seguros + cuotas, metodos)
        return
    primero = _cobrar(db, socio, admin, seguros, metodos)
    _fechar(db, primero, ingreso)

    deuda = {"debe_1": 1, "debe_2": 2, "debe_3": 3}.get(situacion, 0)
    if deuda:
        cuotas = cuotas[:-deuda]
    if situacion == "solo_seguro":
        return
    for i, cuota in enumerate(cuotas):
        ultima = i == len(cuotas) - 1
        monto = D(20000) if situacion == "parcial_cuota" and ultima else None
        descuento = D(10) if situacion == "descuento" and ultima else D(0)
        cobro = _cobrar(db, socio, admin, [cuota], metodos, monto=monto, descuento=descuento)
        if situacion == "cobro_anulado" and ultima:
            svc_cobros.anular_cobro(db, cobro.id, "Se cobró al socio equivocado (prueba)", admin)
        else:
            _fechar(db, cobro, cuota.periodo)


def cargar(db: Session) -> int:
    if socios_de_prueba(db):
        print("Ya hay datos de prueba cargados. Borralos antes con: ... datos_prueba borrar")
        return 1
    admin = db.scalars(select(Usuario).where(Usuario.rol == Rol.ADMIN, Usuario.activo).order_by(Usuario.id)).first()
    categorias = {c.anio_referencia: c.id for c in db.scalars(select(Categoria))}
    aranceles = {a.nombre: a.id for a in db.scalars(select(Arancel))}
    metodos = {m.nombre: m for m in db.scalars(select(MetodoPago))}
    if admin is None or not categorias:
        print("Faltan los catálogos o un administrador: primero ejecutá app.infraestructura.inicializar")
        return 1
    dnis = [f"{PREFIJO_DNI}{i:02d}" for i in range(1, len(SOCIOS) + 1)]
    if db.scalar(select(func.count()).select_from(Persona).where(Persona.dni.in_(dnis))):
        print(f"Hay personas con DNI {PREFIJO_DNI}xx que no son datos de prueba; no se carga nada.")
        return 1

    for dni, (nombre, apellido, anio, arancel, seguro, meses, situacion) in zip(dnis, SOCIOS):
        socio = svc_socios.crear(db, SocioCrear(
            dni=dni, nombre=nombre, apellido=apellido, fecha_nacimiento=date(anio, 5, 15), genero="M",
            direccion=MARCA, adulto_nombre=f"Responsable de {nombre}", adulto_telefono="381 000-0000",
            categoria_id=categorias[anio], arancel_id=aranceles[arancel], modalidad_seguro=seguro,
            fecha_ingreso=_fecha_ingreso(meses)))
        _aplicar(db, socio, situacion, admin, metodos["Efectivo"], metodos["Transferencia"],
                 metodos["Tarjeta de débito"])
        print(f"  Nº {socio.numero_socio:04d}  {apellido}, {nombre:<10}  {arancel:<11}  {situacion}")
    n = db.scalar(select(func.count()).select_from(Cobro).where(Cobro.socio_id.in_(socios_de_prueba(db))))
    print(f"Listo: {len(SOCIOS)} socios de prueba y {n} cobros.")
    return 0


def borrar(db: Session) -> int:
    ids = socios_de_prueba(db)
    if not ids:
        print("No hay datos de prueba.")
        return 0
    cobros = list(db.scalars(select(Cobro.id).where(Cobro.socio_id.in_(ids))))
    liquidadas = sorted({f"{l.periodo:%m/%Y}" for l in db.scalars(
        select(Liquidacion).join(Cargo, Cargo.liquidacion_id == Liquidacion.id).where(Cargo.socio_id.in_(ids)))})
    if liquidadas:
        print(f"Hay cuotas de prueba en liquidaciones cerradas ({', '.join(liquidadas)}). Anulá esas "
              "liquidaciones desde el sistema antes de borrar los datos de prueba.")
        return 1
    print(f"Se van a borrar {len(ids)} socios de prueba y sus {len(cobros)} cobros.")
    print("Si hay una liquidación en borrador, recalculala después de borrar.")
    if input("Escribí SI para continuar: ").strip() != "SI":
        print("Cancelado.")
        return 1
    db.execute(delete(CobroMetodoPago).where(CobroMetodoPago.cobro_id.in_(cobros)))
    db.execute(delete(CobroCargo).where(CobroCargo.cobro_id.in_(cobros)))
    db.execute(delete(Cobro).where(Cobro.id.in_(cobros)))
    db.execute(delete(Cargo).where(Cargo.socio_id.in_(ids)))
    db.execute(delete(Socio).where(Socio.id.in_(ids)))
    # La persona se conserva si además es usuario o profesor
    db.execute(delete(Persona).where(Persona.id.in_(ids), Persona.id.not_in(select(Usuario.id)),
                                     Persona.id.not_in(select(Profesor.id))))
    # Si no quedó ningún cobro, la numeración de comprobantes vuelve a empezar en 1
    if not db.scalar(select(func.count()).select_from(Cobro)):
        db.execute(text("SELECT setval(pg_get_serial_sequence('cobro', 'id'), 1, false)"))
        print("No quedan cobros: el próximo comprobante será el 0001-00000001.")
    db.commit()
    print("Datos de prueba borrados.")
    return 0


def main() -> int:
    acciones = {"cargar": cargar, "borrar": borrar}
    if len(sys.argv) != 2 or sys.argv[1] not in acciones:
        print("Uso: python -m app.infraestructura.datos_prueba cargar | borrar")
        return 2
    with SessionLocal() as db:
        return acciones[sys.argv[1]](db)


if __name__ == "__main__":
    sys.exit(main())
