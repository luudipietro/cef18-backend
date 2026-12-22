"""Pruebas sobre una base PostgreSQL separada (cef18_test, creada por docker/init.sql)."""
import os

# La exigencia de abrir la caja antes de cobrar en efectivo se prueba aparte (test_caja.py)
os.environ.setdefault("CAJA_EXIGE_APERTURA", "false")
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api.main import app
from app.dominio import Arancel, Base, Categoria, MetodoPago, Persona, Producto, Rol, TipoProducto, Usuario
from app.infraestructura import limite_login
from app.infraestructura.config import get_settings
from app.infraestructura.db import get_db
from app.infraestructura.seguridad import hash_password

engine = create_engine(get_settings().test_database_url)
TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
PASSWORD = "clave-de-prueba"


@pytest.fixture(scope="session", autouse=True)
def esquema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def sin_intentos_fallidos():
    limite_login.reiniciar()
    yield
    limite_login.reiniciar()


@pytest.fixture
def db():
    tablas = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as con:
        con.execute(text(f"TRUNCATE {tablas} RESTART IDENTITY CASCADE"))
    s = TestSession()
    s.add_all([Categoria(nombre="Cat. 2014", anio_referencia=2014),
               Categoria(nombre="Cat. 2015", anio_referencia=2015)])
    s.add_all([Arancel(nombre="Completa", monto=Decimal(45000)), Arancel(nombre="Beca", monto=Decimal(0)),
               Arancel(nombre="2 Hermanos", monto=Decimal(40000))])  # ids 1, 2 y 3
    s.add_all([
        Producto(nombre="Cuota social", tipo=TipoProducto.CUOTA),
        Producto(nombre="Seguro anual", tipo=TipoProducto.SEGURO, precio_base=Decimal(50000),
                 permite_cuotas=True, cantidad_cuotas=2, precio_cuota=Decimal(30000)),
    ])
    s.add_all([MetodoPago(nombre="Efectivo", es_efectivo=True), MetodoPago(nombre="Transferencia")])
    for dni, user, rol in [("1", "admin", Rol.ADMIN), ("2", "secretario", Rol.SECRETARIO),
                           ("3", "pagos", Rol.ENCARGADO_PAGOS)]:
        p = Persona(dni=dni * 8, nombre=user.title(), apellido="Prueba")
        s.add(p)
        s.flush()
        s.add(Usuario(id=p.id, username=user, password_hash=hash_password(PASSWORD), rol=rol))
    s.commit()
    yield s
    s.close()


@pytest.fixture
def client(db):
    def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _token(client, username):
    r = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def h_secretario(client):
    return _token(client, "secretario")


@pytest.fixture
def h_admin(client):
    return _token(client, "admin")


@pytest.fixture
def h_pagos(client):
    return _token(client, "pagos")


def datos_socio(**extra):
    base = {"dni": "45123456", "nombre": "Tomás", "apellido": "Pérez", "categoria_id": 1, "arancel_id": 1,
            "fecha_ingreso": date.today().replace(day=1).isoformat(), "adulto_nombre": "Ana Pérez",
            "adulto_telefono": "381 555-0000"}
    base.update(extra)
    return base


@pytest.fixture
def socio(client, h_secretario):
    r = client.post("/socios", json=datos_socio(), headers=h_secretario)
    assert r.status_code == 201, r.text
    return r.json()


def pendientes(client, h, socio_id):
    e = client.get(f"/socios/{socio_id}/estado-cuenta", headers=h).json()
    return {c["detalle"]: c for c in e["pendientes"]}, e


def cobrar(client, h, socio_id, lineas, pagos):
    return client.post("/cobros", json={"socio_id": socio_id, "lineas": lineas, "pagos": pagos}, headers=h)


def pagar_seguro(client, h, socio_id):
    """Cancela el seguro (pago único) para habilitar el cobro de cuotas (RN-11)."""
    p, _ = pendientes(client, h, socio_id)
    seguro = next(c for c in p.values() if c["tipo"] == "SEGURO")
    r = cobrar(client, h, socio_id, [{"cargo_id": seguro["id"]}], [{"metodo_pago_id": 1, "monto": seguro["saldo"]}])
    assert r.status_code == 201, r.text
