from datetime import date

import pytest

from app.core.config import get_settings


def pendientes(client, h, socio_id):
    e = client.get(f"/socios/{socio_id}/estado-cuenta", headers=h).json()
    return {c["tipo"]: c for c in e["pendientes"]}, e


def cobrar(client, h, socio_id, lineas, pagos):
    return client.post("/cobros", json={"socio_id": socio_id, "lineas": lineas, "pagos": pagos}, headers=h)


def test_cobro_total_marca_pagado_y_emite_comprobante(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["CUOTA"]["id"]}],
               [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 201, r.text
    comp = r.json()
    assert comp["total"] == 45000
    assert comp["numero"] == "0001-00000001"
    assert comp["total_en_letras"] == "Son pesos cuarenta y cinco mil."
    p2, e = pendientes(client, h_secretario, socio["id"])
    assert "CUOTA" not in p2
    assert e["temporada"][date.today().month - 1] == "P"


def test_un_cobro_cancela_varios_cargos_con_dos_metodos(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"],
               [{"cargo_id": p["MATRICULA"]["id"]}, {"cargo_id": p["SEGURO"]["id"]}],
               [{"metodo_pago_id": 1, "monto": 40000}, {"metodo_pago_id": 2, "monto": 20000}])
    assert r.status_code == 201, r.text
    assert {x["metodo"]: x["monto"] for x in r.json()["pagos"]} == {"Efectivo": 40000, "Transferencia": 20000}
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert set(p2) == {"CUOTA"}


def test_pago_parcial_deja_cargo_parcial_y_luego_se_completa(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    seguro = p["SEGURO"]["id"]
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro, "monto_nominal": 20000}],
               [{"metodo_pago_id": 1, "monto": 20000}])
    assert r.status_code == 201
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert p2["SEGURO"]["estado"] == "PARCIAL"
    assert p2["SEGURO"]["saldo"] == 30000
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro}], [{"metodo_pago_id": 1, "monto": 30000}])
    assert r.status_code == 201
    p3, _ = pendientes(client, h_secretario, socio["id"])
    assert "SEGURO" not in p3


def test_monto_mayor_al_saldo_rechazado(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["MATRICULA"]["id"], "monto_nominal": 99999}],
               [{"metodo_pago_id": 1, "monto": 99999}])
    assert r.status_code == 422
    assert "supera el saldo" in r.json()["detail"]


def test_suma_de_metodos_debe_coincidir_con_total(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["CUOTA"]["id"]}],
               [{"metodo_pago_id": 1, "monto": 40000}])
    assert r.status_code == 422
    assert "no coincide" in r.json()["detail"]
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert p2["CUOTA"]["estado"] == "PENDIENTE"  # no quedó nada registrado


def test_descuento_requiere_motivo_y_autorizacion_de_admin(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    cuota = p["CUOTA"]["id"]
    sin_motivo = cobrar(client, h_secretario, socio["id"], [{"cargo_id": cuota, "descuento_pct": 10,
                                                             "autorizado_por": 1}],
                        [{"metodo_pago_id": 1, "monto": 40500}])
    assert sin_motivo.status_code == 422
    autoriza_secretario = cobrar(client, h_secretario, socio["id"],
                                 [{"cargo_id": cuota, "descuento_pct": 10, "motivo_descuento": "adelanto",
                                   "autorizado_por": 2}], [{"metodo_pago_id": 1, "monto": 40500}])
    assert autoriza_secretario.status_code == 422


def test_descuento_registra_monto_cobrado_y_cancela_la_deuda(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"],
               [{"cargo_id": p["CUOTA"]["id"], "descuento_pct": 10, "motivo_descuento": "Pago adelantado",
                 "autorizado_por": 1}], [{"metodo_pago_id": 1, "monto": 40500}])
    assert r.status_code == 201, r.text
    linea = r.json()["lineas"][0]
    assert linea["monto_nominal"] == 45000
    assert linea["monto_cobrado"] == 40500  # base para la liquidación a profesores
    assert linea["autorizado_por"] == "PRUEBA, Admin"
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert "CUOTA" not in p2  # el descuento no deja saldo pendiente


def test_cargo_de_otro_socio_rechazado(client, h_secretario, socio):
    from tests.conftest import datos_socio
    otro = client.post("/socios", json=datos_socio(dni="48111000"), headers=h_secretario).json()
    p, _ = pendientes(client, h_secretario, otro["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["CUOTA"]["id"]}],
               [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 422


def test_cargo_pagado_no_admite_segundo_cobro(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    linea = [{"cargo_id": p["MATRICULA"]["id"]}]
    assert cobrar(client, h_secretario, socio["id"], linea, [{"metodo_pago_id": 1, "monto": 10000}]).status_code == 201
    assert cobrar(client, h_secretario, socio["id"], linea, [{"metodo_pago_id": 1, "monto": 10000}]).status_code == 409


def test_anulacion_deja_trazabilidad_y_bloquea_cobro(client, h_admin, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    cuota = p["CUOTA"]["id"]
    r = client.post(f"/cargos/{cuota}/anular", json={"motivo": "Lesión"}, headers=h_admin)
    assert r.status_code == 200
    assert r.json()["estado"] == "ANULADO"
    assert r.json()["motivo_anulacion"] == "Lesión"
    _, e = pendientes(client, h_secretario, socio["id"])
    assert e["temporada"][date.today().month - 1] == "A"
    assert any(c["id"] == cuota for c in e["cargos"])  # no se borra
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": cuota}], [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 409


def test_no_se_anula_un_cargo_con_pagos(client, h_admin, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["SEGURO"]["id"], "monto_nominal": 1000}],
           [{"metodo_pago_id": 1, "monto": 1000}])
    r = client.post(f"/cargos/{p['SEGURO']['id']}/anular", json={"motivo": "error"}, headers=h_admin)
    assert r.status_code == 409


def test_generacion_mensual_no_duplica_y_respeta_beca(client, h_admin, h_secretario, socio):
    from tests.conftest import datos_socio
    becado = client.post("/socios", json=datos_socio(dni="49000000", arancel_id=2), headers=h_secretario).json()
    r1 = client.post("/cargos/generar-mensual", json={"periodo": "2027-01"}, headers=h_admin).json()
    r2 = client.post("/cargos/generar-mensual", json={"periodo": "2027-01"}, headers=h_admin).json()
    assert (r1["generados"], r1["ya_existentes"]) == (2, 0)
    assert (r2["generados"], r2["ya_existentes"]) == (0, 2)
    e = client.get(f"/socios/{becado['id']}/estado-cuenta", params={"anio": 2027}, headers=h_secretario).json()
    assert e["temporada"][0] == "P"  # beca: arancel 0, nada que cobrar


def test_cuota_adelantada(client, h_secretario, socio):
    r = client.post("/cargos/cuota-adelantada", json={"socio_id": socio["id"], "periodo": "2027-03"},
                    headers=h_secretario)
    assert r.status_code == 200
    assert r.json()["detalle"] == "Cuota social · Marzo 2027"
    again = client.post("/cargos/cuota-adelantada", json={"socio_id": socio["id"], "periodo": "2027-03"},
                        headers=h_secretario)
    assert again.json()["id"] == r.json()["id"]


@pytest.fixture
def regla_seguro():
    s = get_settings()
    s.seguro_antes_que_cuota = True
    yield
    s.seguro_antes_que_cuota = False


def test_regla_configurable_seguro_antes_que_cuota(client, h_secretario, socio, regla_seguro):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["CUOTA"]["id"]}],
               [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 422
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p["CUOTA"]["id"]}, {"cargo_id": p["SEGURO"]["id"]}],
               [{"metodo_pago_id": 1, "monto": 95000}])
    assert r.status_code == 201
