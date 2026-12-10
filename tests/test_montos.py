"""Edición de montos por el administrador: cuota por arancel, monto por cuota del profesor y seguro."""
from tests.conftest import cobrar, datos_socio, pagar_seguro, pendientes

COMPLETA = {"nombre": "Completa", "monto": 45000, "monto_profesor": 0, "activo": True}


def cuota(client, h, socio_id):
    p, _ = pendientes(client, h, socio_id)
    return next((c for c in p.values() if c["tipo"] == "CUOTA"), None)


def test_solo_el_administrador_edita_montos(client, h_secretario, h_pagos, h_admin):
    for h in (h_secretario, h_pagos):
        assert client.get("/montos", headers=h).status_code == 403
        assert client.put("/montos/aranceles/1", json=COMPLETA, headers=h).status_code == 403
    r = client.get("/montos", headers=h_admin)
    assert r.status_code == 200
    assert {a["nombre"] for a in r.json()["aranceles"]} == {"Completa", "Beca", "2 Hermanos"}
    assert r.json()["seguro"]["precio_base"] == 50000


def test_cambiar_el_monto_regenera_las_cuotas_pendientes(client, h_admin, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    anterior = cuota(client, h_secretario, socio["id"])
    resumen = client.get("/montos", headers=h_admin).json()
    assert next(a for a in resumen["aranceles"] if a["id"] == 1)["cuotas_pendientes"] == 1
    r = client.put("/montos/aranceles/1", json={**COMPLETA, "monto": 48000, "monto_profesor": 5000}, headers=h_admin)
    assert r.status_code == 200 and r.json() == {"regenerados": 1}
    nueva = cuota(client, h_secretario, socio["id"])
    assert nueva["id"] != anterior["id"] and nueva["saldo"] == 48000 and nueva["detalle"] == anterior["detalle"]
    _, e = pendientes(client, h_secretario, socio["id"])
    anulada = next(c for c in e["cargos"] if c["id"] == anterior["id"])
    assert anulada["estado"] == "ANULADO" and "$ 45.000 → $ 48.000" in anulada["motivo_anulacion"]
    aranceles = {a["id"]: a for a in client.get("/aranceles", headers=h_secretario).json()}
    assert aranceles[1]["monto"] == 48000 and aranceles[1]["monto_profesor"] == 5000
    # Un socio nuevo ya se genera con el monto nuevo
    r = client.post("/socios", json=datos_socio(dni="47000000"), headers=h_secretario)
    assert cuota(client, h_secretario, r.json()["id"])["saldo"] == 48000


def test_las_cuotas_con_pagos_no_cambian(client, h_admin, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    c = cuota(client, h_secretario, socio["id"])
    cobrar(client, h_secretario, socio["id"], [{"cargo_id": c["id"], "monto_nominal": 10000}],
           [{"metodo_pago_id": 1, "monto": 10000}])
    r = client.put("/montos/aranceles/1", json={**COMPLETA, "monto": 50000}, headers=h_admin)
    assert r.json() == {"regenerados": 0}
    parcial = cuota(client, h_secretario, socio["id"])
    assert parcial["id"] == c["id"] and parcial["saldo"] == 35000


def test_solo_el_monto_del_profesor_no_regenera(client, h_admin, h_secretario, socio):
    r = client.put("/montos/aranceles/1", json={**COMPLETA, "monto_profesor": 6000}, headers=h_admin)
    assert r.json() == {"regenerados": 0}


def test_cuota_a_cero_queda_pagada(client, h_admin, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    client.put("/montos/aranceles/1", json={**COMPLETA, "monto": 0}, headers=h_admin)
    assert cuota(client, h_secretario, socio["id"]) is None


def test_crear_y_desactivar_aranceles(client, h_admin, h_secretario, socio):
    nuevo = {"nombre": "Media Beca", "monto": 23000, "monto_profesor": 2500, "activo": True}
    r = client.post("/montos/aranceles", json=nuevo, headers=h_admin)
    assert r.status_code == 201
    assert client.post("/montos/aranceles", json={**nuevo, "nombre": "media beca"}, headers=h_admin).status_code == 409
    assert "Media Beca" in {a["nombre"] for a in client.get("/aranceles", headers=h_secretario).json()}
    # Completa tiene un socio activo: no se desactiva
    r = client.put("/montos/aranceles/1", json={**COMPLETA, "activo": False}, headers=h_admin)
    assert r.status_code == 409 and "1 socio activo" in r.json()["detail"]
    r = client.put("/montos/aranceles/3", json={"nombre": "2 Hermanos", "monto": 40000, "monto_profesor": 0,
                                                "activo": False}, headers=h_admin)
    assert r.status_code == 200
    assert "2 Hermanos" not in {a["nombre"] for a in client.get("/aranceles", headers=h_secretario).json()}
    assert client.put("/montos/aranceles/1", json={**COMPLETA, "monto": -1}, headers=h_admin).status_code == 422


def test_cambiar_el_precio_del_seguro(client, h_admin, h_secretario, socio):
    # socio: pago único pendiente. otro: en cuotas, con la 1ª paga.
    r = client.post("/socios", json=datos_socio(dni="46000000", modalidad_seguro="CUOTAS"), headers=h_secretario)
    otro = r.json()
    p, _ = pendientes(client, h_secretario, otro["id"])
    primera = next(c for d, c in p.items() if d.endswith("1/2"))
    cobrar(client, h_secretario, otro["id"], [{"cargo_id": primera["id"]}], [{"metodo_pago_id": 1, "monto": 30000}])

    assert client.get("/montos", headers=h_admin).json()["seguro"]["cargos_pendientes"] == 2
    r = client.put("/montos/seguro", json={"precio_base": 55000, "precio_cuota": 32000}, headers=h_admin)
    assert r.status_code == 200 and r.json() == {"regenerados": 2}
    p, _ = pendientes(client, h_secretario, socio["id"])
    assert [c["saldo"] for c in p.values() if c["tipo"] == "SEGURO"] == [55000]
    p, _ = pendientes(client, h_secretario, otro["id"])
    assert [(d, c["saldo"]) for d, c in p.items() if c["tipo"] == "SEGURO"] == [("Seguro anual · cuota 2/2", 32000)]
    assert client.put("/montos/seguro", json={"precio_base": 55000}, headers=h_admin).status_code == 422
