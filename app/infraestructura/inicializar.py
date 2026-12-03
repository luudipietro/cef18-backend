"""Inicialización de PRODUCCIÓN: catálogos del club y primer administrador. No carga socios.

Uso:  python -m app.infraestructura.inicializar   (después de `alembic upgrade head`)
Es idempotente: si los catálogos o los usuarios ya existen, no hace nada. El primer administrador se toma
de las variables de entorno ADMIN_USUARIO, ADMIN_PASSWORD, ADMIN_DNI, ADMIN_NOMBRE y ADMIN_APELLIDO.
Los montos de aranceles y seguro son los vigentes en la planilla del club (agosto 2026) y deben revisarse.
"""
import os
import sys
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dominio import Arancel, Categoria, MetodoPago, Persona, Producto, Rol, TipoProducto, Usuario
from app.infraestructura.db import SessionLocal
from app.infraestructura.seguridad import hash_password

D = Decimal


def cargar_catalogos(db: Session) -> bool:
    if db.scalar(select(Categoria).limit(1)) is not None:
        return False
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
    ])
    db.add_all([
        MetodoPago(nombre="Efectivo", es_efectivo=True),
        MetodoPago(nombre="Transferencia"),
        MetodoPago(nombre="Tarjeta de débito"),
    ])
    db.commit()
    return True


def crear_primer_admin(db: Session) -> str:
    if (db.scalar(select(func.count()).select_from(Usuario)) or 0) > 0:
        return "ya hay usuarios: no se crea el administrador inicial"
    faltan = [v for v in ("ADMIN_USUARIO", "ADMIN_PASSWORD", "ADMIN_DNI") if not os.environ.get(v)]
    if faltan:
        return f"no se creó el administrador: faltan las variables {', '.join(faltan)}"
    password = os.environ["ADMIN_PASSWORD"]
    if len(password) < 8:
        return "no se creó el administrador: ADMIN_PASSWORD debe tener al menos 8 caracteres"
    persona = Persona(dni=os.environ["ADMIN_DNI"].replace(".", ""), nombre=os.environ.get("ADMIN_NOMBRE", "Administrador"),
                      apellido=os.environ.get("ADMIN_APELLIDO", "CEF 18"))
    db.add(persona)
    db.flush()
    db.add(Usuario(id=persona.id, username=os.environ["ADMIN_USUARIO"].strip().lower(),
                   password_hash=hash_password(password), rol=Rol.ADMIN))
    db.commit()
    return f"administrador «{os.environ['ADMIN_USUARIO'].strip().lower()}» creado"


def main() -> int:
    with SessionLocal() as db:
        print("Catálogos:", "cargados" if cargar_catalogos(db) else "ya existían")
        print("Usuarios:", crear_primer_admin(db))
    return 0


if __name__ == "__main__":
    sys.exit(main())
