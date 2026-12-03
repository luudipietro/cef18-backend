"""Carga datos iniciales de DESARROLLO: catálogos, usuarios de prueba y socios ficticios.

Uso:  python -m app.seed            (sobre una base vacía, después de `alembic upgrade head`)
Todos los socios son inventados; no se usan datos reales del club.
"""
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.models import (Arancel, Categoria, Cobro, EstadoCargo, MetodoPago, ModalidadSeguro, Persona, Producto,
                        Rol, TipoProducto, Usuario)
from app.schemas.cobros import CobroIn, LineaCobroIn, PagoIn
from app.schemas.socios import SocioCrear
from app.services import cargos as svc_cargos
from app.services import cobros as svc_cobros
from app.services import socios as svc_socios

D = Decimal


def cargar_catalogos(db: Session) -> None:
    db.add_all([Categoria(nombre=f"Cat. {a}", anio_referencia=a) for a in range(2006, 2023)])
    db.add_all([
        Arancel(nombre="Completa", monto=D(45000)),
        Arancel(nombre="2 Hermanos", monto=D(40000)),
        Arancel(nombre="3 Hermanos", monto=D(35000)),
        Arancel(nombre="Media Beca", monto=D(23000)),
        Arancel(nombre="Beca", monto=D(0)),
    ])
    db.add_all([
        Producto(nombre="Cuota social", tipo=TipoProducto.CUOTA, precio_base=D(0)),
        Producto(nombre="Seguro anual", tipo=TipoProducto.SEGURO, precio_base=D(50000), permite_cuotas=True,
                 cantidad_cuotas=2, precio_cuota=D(30000)),
        Producto(nombre="Matrícula / Inscripción", tipo=TipoProducto.MATRICULA, precio_base=D(10000)),
        Producto(nombre="Torneo Tucumanito", tipo=TipoProducto.TORNEO, precio_base=D(15000)),
        Producto(nombre="Torneo de verano", tipo=TipoProducto.TORNEO, precio_base=D(12000)),
    ])
    db.add_all([
        MetodoPago(nombre="Efectivo", es_efectivo=True),
        MetodoPago(nombre="Transferencia"),
        MetodoPago(nombre="Tarjeta de débito"),
    ])
    db.commit()


def crear_usuario(db: Session, dni: str, nombre: str, apellido: str, username: str, password: str, rol: Rol):
    p = Persona(dni=dni, nombre=nombre, apellido=apellido)
    db.add(p)
    db.flush()
    u = Usuario(id=p.id, username=username, password_hash=hash_password(password), rol=rol)
    db.add(u)
    db.commit()
    return u


NOMBRES = ["Tomás", "Julián", "Sofía", "Lautaro", "Bruno", "Ian", "Mateo", "Benjamín", "Valentino", "Thiago",
           "Santino", "Joaquín", "Bautista", "Felipe", "Lucas", "Martina", "Agustín", "Facundo", "Ciro", "Lorenzo"]
APELLIDOS = ["Pérez", "Pérez", "Pérez", "Pereyra", "Peralta", "Pérez Rojas", "Gómez", "Díaz", "Ruiz", "Medina",
             "Sosa", "Herrera", "Álvarez", "Romero", "Torres", "Acosta", "Luna", "Molina", "Castro", "Vega"]


def cargar_socios(db: Session, admin: Usuario, secretario: Usuario) -> None:
    rnd = random.Random(18)
    hoy = date.today()
    categorias = {c.anio_referencia: c for c in db.scalars(select(Categoria))}
    aranceles = {a.nombre: a for a in db.scalars(select(Arancel))}
    efectivo, transferencia = db.scalars(select(MetodoPago).order_by(MetodoPago.id)).all()[:2]
    for i, (nombre, apellido) in enumerate(zip(NOMBRES, APELLIDOS)):
        anio = rnd.choice(range(2010, 2020))
        arancel = ("2 Hermanos" if apellido == "Pérez" and nombre != "Tomás"
                   else rnd.choice(["Completa"] * 6 + ["Media Beca", "Beca"]))
        ingreso = date(hoy.year, rnd.choice([1, 2, 3, 3, 4, 8]), rnd.randint(1, 20))
        socio = svc_socios.crear(db, SocioCrear(
            dni=str(50_100_000 + i * 7919), nombre=nombre, apellido=apellido,
            fecha_nacimiento=date(anio, rnd.randint(1, 12), rnd.randint(1, 28)), genero="M",
            direccion=f"Calle Ficticia {100 + i * 13}", adulto_nombre=f"{rnd.choice(['Ana', 'Carlos', 'Laura', 'Diego'])} {apellido}",
            adulto_telefono=f"381 555-{1000 + i * 37}", categoria_id=categorias[anio].id,
            arancel_id=aranceles[arancel].id, fecha_ingreso=ingreso,
            modalidad_seguro=rnd.choice([ModalidadSeguro.UNICO, ModalidadSeguro.CUOTAS])))
        # Cuotas desde el ingreso hasta el mes actual
        for mes in range(ingreso.month, hoy.month + 1):
            svc_cargos.generar_cuota(db, socio, f"{hoy.year}-{mes:02d}")
        db.commit()
        estado = svc_socios.estado_cuenta(db, socio.id)
        pendientes = [c for c in estado["pendientes"]]
        # Deja sin pagar los últimos 0-3 meses y la 2ª cuota del seguro a algunos
        deuda_meses = rnd.choice([0, 0, 0, 1, 1, 2, 3])
        cuotas = [c for c in pendientes if c.periodo]
        a_pagar = [c for c in pendientes if not c.periodo and "2/2" not in c.detalle] + \
                  (cuotas[:-deuda_meses] if deuda_meses else cuotas)
        if i == 2 and len(cuotas) > 3:  # un caso de cuota anulada (lesión)
            svc_cargos.anular_cargo(db, cuotas[2].id, "Lesión: no asistió en el período", admin)
            a_pagar = [c for c in a_pagar if c.id != cuotas[2].id]
        # Se cobra mes a mes, como ocurre en la secretaría
        for cargo in sorted(a_pagar, key=lambda c: (c.periodo or "0000", c.id)):
            total = cargo.saldo
            metodo = transferencia if rnd.random() < 0.3 else efectivo
            cobro = svc_cobros.registrar_cobro(db, CobroIn(
                socio_id=socio.id, lineas=[LineaCobroIn(cargo_id=cargo.id)],
                pagos=[PagoIn(metodo_pago_id=metodo.id, monto=total)]), secretario)
            mes = int(cargo.periodo[5:7]) if cargo.periodo else ingreso.month
            dia = ingreso.day if not cargo.periodo else rnd.randint(1, 15)
            cobro.fecha_hora = datetime(hoy.year, mes, min(dia, 28), rnd.randint(9, 14), rnd.randint(0, 59),
                                        tzinfo=UTC) + timedelta(hours=3)
            db.commit()


def main() -> None:
    s = get_settings()
    with SessionLocal() as db:
        if db.scalar(select(Categoria).limit(1)) is not None:
            print("La base ya tiene datos; no se vuelve a cargar el seed.")
            return
        cargar_catalogos(db)
        admin = crear_usuario(db, "20111222", "Lucía", "Benítez", "admin", s.seed_admin_password, Rol.ADMIN)
        secre = crear_usuario(db, "30222333", "Martín", "Gómez", "secretario", s.seed_secretario_password,
                              Rol.SECRETARIO)
        crear_usuario(db, "28333444", "Juan", "Ceballos", "pagos", s.seed_encargado_password, Rol.ENCARGADO_PAGOS)
        cargar_socios(db, admin, secre)
        n_cobros = len(db.scalars(select(Cobro)).all())
        print(f"Seed cargado: 20 socios ficticios, {n_cobros} cobros, 3 usuarios de prueba (ver .env).")


if __name__ == "__main__":
    main()
