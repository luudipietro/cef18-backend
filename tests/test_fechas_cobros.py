"""Cobros de otro día, corrección de la fecha de un cobro (con su historial) e historial de cobros."""
from datetime import datetime, timedelta

from app.aplicacion.fechas import HORA_CLUB, hoy_club
from tests.conftest import cobrar, pagar_seguro, pendientes

HOY = hoy_club()


def club(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(HORA_CLUB)


def seguro_de(client, h, socio_id):
    p, _ = pendientes(client, h, socio_id)
    return next(c for c in p.values() if c["tipo"] == "SEGURO")


def cobrar_seguro(client, h, socio_id, **extra):
    seguro = seguro_de(client, h, socio_id)
    cuerpo = {"socio_id": socio_id, "lineas": [{"cargo_id": seguro["id"]}],
              "pagos": [{"metodo_pago_id": 1, "monto": seguro["saldo"]}], **extra}
    return client.post("/cobros", json=cuerpo, headers=h)


def test_cobro_de_otro_dia_requiere_motivo_y_queda_registrado(client, h_secretario, socio):
    ayer = f"{HOY - timedelta(days=1)}T18:30:00"
    r = cobrar_seguro(client, h_secretario, socio["id"], fecha_hora=ayer)
    assert r.status_code == 422 and "motivo" in r.json()["detail"]
    r = cobrar_seguro(client, h_secretario, socio["id"], fecha_hora=ayer, motivo_fecha="Pagó ayer, no se cargó")
    assert r.status_code == 201, r.text
    c = r.json()
    assert club(c["fecha_hora"]).date() == HOY - timedelta(days=1) and club(c["fecha_hora"]).hour == 18
    [cambio] = c["cambios_fecha"]
    assert cambio["al_registrar"] and cambio["motivo"] == "Pagó ayer, no se cargó"
    assert cambio["usuario"] == "PRUEBA, Secretario"


def test_no_se_cobra_con_fecha_futura(client, h_secretario, socio):
    r = cobrar_seguro(client, h_secretario, socio["id"], fecha_hora=f"{HOY + timedelta(days=1)}T10:00:00",
                      motivo_fecha="Error")
    assert r.status_code == 422 and "futura" in r.json()["detail"]


def test_corregir_la_fecha_deja_historial(client, h_secretario, h_admin, socio):
    c = cobrar_seguro(client, h_secretario, socio["id"]).json()
    original = c["fecha_hora"]
    nueva = f"{HOY - timedelta(days=3)}T10:15:00"
    r = client.post(f"/cobros/{c['cobro_id']}/fecha", json={"fecha_hora": nueva, "motivo": "Se cargó tarde"},
                    headers=h_secretario)
    assert r.status_code == 200, r.text
    assert club(r.json()["fecha_hora"]).date() == HOY - timedelta(days=3)
    r = client.post(f"/cobros/{c['cobro_id']}/fecha", json={"fecha_hora": f"{HOY - timedelta(days=2)}T10:15:00",
                                                            "motivo": "Me equivoqué de día"}, headers=h_admin)
    cambios = r.json()["cambios_fecha"]
    assert len(cambios) == 2 and not cambios[0]["al_registrar"]
    assert club(cambios[0]["fecha_anterior"]) == club(original)
    assert club(cambios[1]["fecha_anterior"]).date() == HOY - timedelta(days=3)
    assert cambios[1]["usuario"] == "PRUEBA, Admin"


def test_reglas_del_cambio_de_fecha(client, h_secretario, h_pagos, socio):
    c = cobrar_seguro(client, h_secretario, socio["id"]).json()
    url = f"/cobros/{c['cobro_id']}/fecha"
    ayer = f"{HOY - timedelta(days=1)}T09:00:00"
    assert client.post(url, json={"fecha_hora": ayer, "motivo": "x"}, headers=h_secretario).status_code == 422
    r = client.post(url, json={"fecha_hora": f"{HOY + timedelta(days=2)}T09:00:00", "motivo": "Futuro"},
                    headers=h_secretario)
    assert r.status_code == 422
    assert client.post(url, json={"fecha_hora": ayer, "motivo": "Prueba"}, headers=h_pagos).status_code == 403
    assert client.post(url, json={"fecha_hora": ayer, "motivo": "Prueba"}, headers=h_secretario).status_code == 200
    r = client.post(url, json={"fecha_hora": ayer, "motivo": "Otra vez"}, headers=h_secretario)
    assert r.status_code == 422 and "igual" in r.json()["detail"]
    client.post(f"/cobros/{c['cobro_id']}/anular", json={"motivo": "Error"}, headers=h_secretario)
    r = client.post(url, json={"fecha_hora": f"{HOY - timedelta(days=4)}T09:00:00", "motivo": "Prueba"},
                    headers=h_secretario)
    assert r.status_code == 409


def test_historial_de_cobros(client, h_secretario, h_pagos, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    cuota = next(c for c in p.values() if c["tipo"] == "CUOTA")
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": cuota["id"]}],
               [{"metodo_pago_id": 2, "monto": cuota["saldo"]}])
    segundo = r.json()
    client.post(f"/cobros/{segundo['cobro_id']}/fecha",
                json={"fecha_hora": f"{HOY - timedelta(days=5)}T11:00:00", "motivo": "Transferencia vieja"},
                headers=h_secretario)

    todos = client.get("/cobros", headers=h_pagos).json()   # el encargado de pagos también consulta
    assert [c["id"] for c in todos] == [1, 2]                # más nuevos primero (por fecha del cobro)
    assert todos[1]["fecha_corregida"] and todos[1]["metodos"] == "Transferencia"
    assert todos[1]["conceptos"].startswith("Cuota")
    hoy = client.get("/cobros", params={"desde": HOY.isoformat(), "hasta": HOY.isoformat()},
                     headers=h_secretario).json()
    assert [c["id"] for c in hoy] == [1]
    assert [c["id"] for c in client.get("/cobros", params={"q": "perez"}, headers=h_secretario).json()] == [1, 2]
    assert [c["id"] for c in client.get("/cobros", params={"q": "0001-00000002"},
                                        headers=h_secretario).json()] == [2]
    assert client.get("/cobros", params={"q": "gomez"}, headers=h_secretario).json() == []
    client.post("/cobros/1/anular", json={"motivo": "Error"}, headers=h_secretario)
    anulados = client.get("/cobros", params={"estado": "ANULADO"}, headers=h_secretario).json()
    assert [c["id"] for c in anulados] == [1]
