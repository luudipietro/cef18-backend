"""Caja diaria: apertura con fondo, ingresos en efectivo derivados de los cobros, egresos, cierre y arqueo."""
from datetime import date, timedelta

import pytest

from app.infraestructura.config import get_settings
from tests.conftest import cobrar, datos_socio, pagar_seguro, pendientes
from tests.test_profesores import datos_profesor

HOY = date.today()


@pytest.fixture(autouse=True)
def exigir_apertura(monkeypatch):
    monkeypatch.setattr(get_settings(), "caja_exige_apertura", True)


def abrir(client, h, fondo=20000):
    r = client.post("/caja/abrir", json={"fondo_inicial": fondo}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def caja(client, h, fecha=None):
    return client.get("/caja", params={"fecha": fecha.isoformat()} if fecha else {}, headers=h).json()


def socio_y_seguro(client, h, dni="45000001"):
    """Socio con su seguro (pago único, $ 50.000) pendiente."""
    socio = client.post("/socios", json=datos_socio(dni=dni), headers=h).json()
    p, _ = pendientes(client, h, socio["id"])
    return socio, next(c for c in p.values() if c["tipo"] == "SEGURO")


def egreso(client, h, **datos):
    return client.post("/caja/egresos", json={"concepto": "GASTO", "monto": 3000, "detalle": "Pelotas", **datos},
                       headers=h)


def test_saldo_con_fondo_efectivo_otros_medios_y_egresos(client, h_secretario):
    abrir(client, h_secretario)
    socio, seguro = socio_y_seguro(client, h_secretario)
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro["id"]}],
               [{"metodo_pago_id": 1, "monto": 30000}, {"metodo_pago_id": 2, "monto": 20000}])
    assert r.status_code == 201, r.text
    assert egreso(client, h_secretario).status_code == 201

    c = caja(client, h_secretario)
    assert (c["estado"], c["fondo_inicial"], c["ingresos"], c["egresos"], c["saldo"]) == \
        ("ABIERTA", 20000, 30000, 3000, 47000)
    assert c["otros_medios"] == [{"metodo": "Transferencia", "cantidad": 1, "total": 20000}]
    assert [m["tipo"] for m in c["movimientos"]] == ["COBRO", "EGRESO"]
    assert c["movimientos"][0]["detalle"] == "Parte en efectivo"
    # La lista de cobros del día muestra cada concepto con su socio, categoría y forma de pago (todos los medios).
    [fila] = c["cobros"]
    assert (fila["socio"], fila["importe"], fila["metodos"], fila["efectivo"], fila["estado"]) == \
        ("PÉREZ, Tomás", 50000, "Efectivo + Transferencia", False, "VIGENTE")
    assert fila["concepto"].startswith("Seguro") and fila["categoria"].startswith("Cat.")


def test_cobros_del_dia_una_fila_por_concepto_y_por_transferencia(client, h_secretario):
    socio, seguro = socio_y_seguro(client, h_secretario)
    p, _ = pendientes(client, h_secretario, socio["id"])
    cuota = next(c for c in p.values() if c["tipo"] == "CUOTA")
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro["id"]}, {"cargo_id": cuota["id"]}],
               [{"metodo_pago_id": 2, "monto": 50000 + cuota["saldo"]}])
    assert r.status_code == 201, r.text   # por transferencia no hace falta abrir la caja
    c = caja(client, h_secretario)
    assert c["movimientos"] == [] and c["ingresos"] == 0
    assert [f["concepto_orden"][0] for f in c["cobros"]] == ["0", "1"]   # seguro primero, después la cuota
    assert {f["metodos"] for f in c["cobros"]} == {"Transferencia"}


def test_abrir_dos_veces_no(client, h_secretario):
    abrir(client, h_secretario)
    assert client.post("/caja/abrir", json={"fondo_inicial": 1}, headers=h_secretario).status_code == 409


def test_cobrar_en_efectivo_exige_la_caja_abierta(client, h_secretario):
    socio, seguro = socio_y_seguro(client, h_secretario)
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro["id"]}], [{"metodo_pago_id": 1, "monto": 50000}])
    assert r.status_code == 409 and "caja de hoy no está abierta" in r.json()["detail"]
    # Por transferencia sí: no entra efectivo
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro["id"]}], [{"metodo_pago_id": 2, "monto": 50000}])
    assert r.status_code == 201
    # Un egreso de hoy también exige la caja abierta
    assert egreso(client, h_secretario).status_code == 409


def test_cobro_de_otro_dia_no_exige_caja(client, h_secretario):
    socio, seguro = socio_y_seguro(client, h_secretario)
    ayer = HOY - timedelta(days=1)
    r = client.post("/cobros", json={"socio_id": socio["id"], "lineas": [{"cargo_id": seguro["id"]}],
                                     "pagos": [{"metodo_pago_id": 1, "monto": 50000}],
                                     "fecha_hora": f"{ayer.isoformat()}T10:00:00", "motivo_fecha": "Se cargó tarde"},
                    headers=h_secretario)
    assert r.status_code == 201, r.text
    c = caja(client, h_secretario, ayer)
    assert (c["estado"], c["ingresos"], c["saldo"]) == ("SIN_ABRIR", 50000, 50000)


def test_cierre_con_diferencia_pide_observacion(client, h_secretario):
    abrir(client, h_secretario, 10000)
    egreso(client, h_secretario, monto=2500)
    url = f"/caja/{HOY.isoformat()}/cerrar"
    r = client.post(url, json={"efectivo_contado": 7000}, headers=h_secretario)
    assert r.status_code == 422 and "observación" in r.json()["detail"]
    r = client.post(url, json={"efectivo_contado": 7000, "observacion": "Faltan 500"}, headers=h_secretario)
    assert r.status_code == 200, r.text
    cierre = r.json()["cierre"]
    assert (cierre["saldo_esperado"], cierre["diferencia"], cierre["diferencia_actual"]) == (7500, -500, -500)
    assert client.post(url, json={"efectivo_contado": 7500}, headers=h_secretario).status_code == 409


def test_cambios_despues_del_cierre_recalculan(client, h_secretario):
    abrir(client, h_secretario, 0)
    socio, seguro = socio_y_seguro(client, h_secretario)
    cobro = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro["id"]}],
                   [{"metodo_pago_id": 1, "monto": 50000}]).json()
    client.post(f"/caja/{HOY.isoformat()}/cerrar", json={"efectivo_contado": 50000}, headers=h_secretario)

    client.post(f"/cobros/{cobro['cobro_id']}/anular", json={"motivo": "Socio equivocado"}, headers=h_secretario)
    assert egreso(client, h_secretario, monto=1000).status_code == 201  # con la caja cerrada se permite
    c = caja(client, h_secretario)
    assert c["estado"] == "CERRADA" and c["saldo"] == -1000
    assert c["cierre"]["diferencia"] == 0 and c["cierre"]["diferencia_actual"] == 51000
    textos = [x["texto"] for x in c["cambios_posteriores"]]
    assert any("anulado" in t for t in textos) and any("después del cierre" in t for t in textos)


def test_egreso_olvidado_de_otro_dia_y_anulacion(client, h_secretario):
    ayer = HOY - timedelta(days=1)
    r = egreso(client, h_secretario, fecha=ayer.isoformat())  # otro día: no exige la caja de hoy
    assert r.status_code == 201, r.text
    mov = r.json()["movimientos"][0]
    assert r.json()["fecha"] == ayer.isoformat() and mov["fecha_registro"] is not None
    assert egreso(client, h_secretario, fecha=(HOY + timedelta(days=1)).isoformat()).status_code == 422

    r = client.post(f"/caja/egresos/{mov['id']}/anular", json={"motivo": "Cargado dos veces"}, headers=h_secretario)
    assert r.status_code == 200 and r.json()["egresos"] == 0
    assert r.json()["movimientos"][0]["estado"] == "ANULADO"


def test_validaciones_de_egresos(client, h_secretario):
    abrir(client, h_secretario)
    assert egreso(client, h_secretario, detalle="").status_code == 422                       # gasto sin detalle
    assert egreso(client, h_secretario, concepto="ADELANTO").status_code == 422              # sin profesor
    assert egreso(client, h_secretario, concepto="DEVOLUCION", detalle="Pagó dos veces").status_code == 422
    socio, _ = socio_y_seguro(client, h_secretario)
    r = egreso(client, h_secretario, concepto="DEVOLUCION", socio_id=socio["id"], detalle="Pagó dos veces")
    assert r.status_code == 201
    devs = client.get(f"/caja/devoluciones/{socio['id']}", headers=h_secretario).json()
    assert len(devs) == 1 and devs[0]["monto"] == 3000


def test_adelanto_se_descuenta_en_la_liquidacion(client, h_secretario, h_admin, h_pagos):
    profe = client.post("/profesores", json=datos_profesor(), headers=h_admin).json()
    abrir(client, h_secretario)
    r = egreso(client, h_secretario, concepto="ADELANTO", profesor_id=profe["id"], monto=8000, detalle=None)
    assert r.status_code == 201, r.text
    adelanto = r.json()["movimientos"][0]

    liq = client.post("/liquidaciones", json={"periodo": f"{HOY:%Y-%m}", "fecha_hasta": HOY.isoformat()},
                      headers=h_pagos).json()
    assert liq["total_adelantos"] == 8000 and liq["neto"] == liq["total"] - 8000
    assert liq["adelantos"][0]["profesor_id"] == profe["id"]

    client.post(f"/liquidaciones/{liq['id']}/cerrar", headers=h_pagos)
    r = client.post(f"/caja/egresos/{adelanto['id']}/anular", json={"motivo": "Error"}, headers=h_secretario)
    assert r.status_code == 409 and "liquidación" in r.json()["detail"]
    assert caja(client, h_secretario)["movimientos"][0]["descontado"] is True

    client.post(f"/liquidaciones/{liq['id']}/anular", json={"motivo": "Rehacer"}, headers=h_pagos)
    r = client.post(f"/caja/egresos/{adelanto['id']}/anular", json={"motivo": "Error"}, headers=h_secretario)
    assert r.status_code == 200


def test_permisos_de_caja(client, h_pagos, h_secretario):
    assert client.get("/caja", headers=h_pagos).status_code == 200
    assert client.post("/caja/abrir", json={"fondo_inicial": 0}, headers=h_pagos).status_code == 403
    abrir(client, h_secretario)
    assert egreso(client, h_pagos).status_code == 403
    assert client.post(f"/caja/{HOY.isoformat()}/cerrar", json={"efectivo_contado": 0},
                       headers=h_pagos).status_code == 403
