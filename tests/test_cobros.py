from datetime import date

import pytest

from app.infraestructura.config import get_settings
from tests.conftest import cobrar, datos_socio, pagar_seguro, pendientes

CUOTA_MES = f"Cuota social · {['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'][date.today().month - 1]} {date.today().year}"
SEGURO = "Seguro anual · pago único"


def test_cobro_de_seguro_y_cuota_juntos_emite_comprobante(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}, {"cargo_id": p[CUOTA_MES]["id"]}],
               [{"metodo_pago_id": 1, "monto": 95000}])
    assert r.status_code == 201, r.text
    comp = r.json()
    assert comp["total"] == 95000
    assert comp["numero"] == "0001-00000001"
    assert comp["total_en_letras"] == "Son pesos noventa y cinco mil."
    p2, e = pendientes(client, h_secretario, socio["id"])
    assert p2 == {}
    assert e["temporada"][date.today().month - 1] == "P"


def test_no_se_cobra_la_cuota_sin_el_seguro(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[CUOTA_MES]["id"]}],
               [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 422
    assert "seguro" in r.json()["detail"]


def test_con_seguro_en_cuotas_alcanza_la_primera(client, h_secretario):
    socio = client.post("/socios", json=datos_socio(modalidad_seguro="CUOTAS"), headers=h_secretario).json()
    p, _ = pendientes(client, h_secretario, socio["id"])
    primera, segunda = p["Seguro anual · cuota 1/2"], p["Seguro anual · cuota 2/2"]
    sin_primera = cobrar(client, h_secretario, socio["id"], [{"cargo_id": segunda["id"]}, {"cargo_id": p[CUOTA_MES]["id"]}],
                         [{"metodo_pago_id": 1, "monto": 75000}])
    assert sin_primera.status_code == 422
    con_primera = cobrar(client, h_secretario, socio["id"], [{"cargo_id": primera["id"]}, {"cargo_id": p[CUOTA_MES]["id"]}],
                         [{"metodo_pago_id": 1, "monto": 75000}])
    assert con_primera.status_code == 201, con_primera.text
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert set(p2) == {"Seguro anual · cuota 2/2"}


def test_seguro_pagado_parcialmente_no_habilita_la_cuota(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"],
               [{"cargo_id": p[SEGURO]["id"], "monto_nominal": 10000}, {"cargo_id": p[CUOTA_MES]["id"]}],
               [{"metodo_pago_id": 1, "monto": 55000}])
    assert r.status_code == 422


def test_cobro_dividido_en_dos_metodos(client, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[CUOTA_MES]["id"]}],
               [{"metodo_pago_id": 1, "monto": 25000}, {"metodo_pago_id": 2, "monto": 20000}])
    assert r.status_code == 201, r.text
    assert {x["metodo"]: x["monto"] for x in r.json()["pagos"]} == {"Efectivo": 25000, "Transferencia": 20000}


def test_pago_parcial_del_seguro_y_luego_se_completa(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    seguro = p[SEGURO]["id"]
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro, "monto_nominal": 20000}],
               [{"metodo_pago_id": 1, "monto": 20000}])
    assert r.status_code == 201
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert p2[SEGURO]["estado"] == "PARCIAL"
    assert p2[SEGURO]["saldo"] == 30000
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": seguro}], [{"metodo_pago_id": 1, "monto": 30000}])
    assert r.status_code == 201
    p3, _ = pendientes(client, h_secretario, socio["id"])
    assert SEGURO not in p3


def test_monto_mayor_al_saldo_rechazado(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"], "monto_nominal": 99999}],
               [{"metodo_pago_id": 1, "monto": 99999}])
    assert r.status_code == 422
    assert "supera el saldo" in r.json()["detail"]


def test_suma_de_metodos_debe_coincidir_con_total(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}],
               [{"metodo_pago_id": 1, "monto": 40000}])
    assert r.status_code == 422
    assert "no coincide" in r.json()["detail"]
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert p2[SEGURO]["estado"] == "PENDIENTE"  # no quedó nada registrado


def test_descuento_requiere_motivo_y_autorizacion_de_admin(client, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    cuota = p[CUOTA_MES]["id"]
    sin_motivo = cobrar(client, h_secretario, socio["id"], [{"cargo_id": cuota, "descuento_pct": 10, "autorizado_por": 1}],
                        [{"metodo_pago_id": 1, "monto": 40500}])
    assert sin_motivo.status_code == 422
    autoriza_secretario = cobrar(client, h_secretario, socio["id"],
                                 [{"cargo_id": cuota, "descuento_pct": 10, "motivo_descuento": "adelanto",
                                   "autorizado_por": 2}], [{"metodo_pago_id": 1, "monto": 40500}])
    assert autoriza_secretario.status_code == 422


def test_descuento_registra_monto_cobrado_y_cancela_la_deuda(client, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"],
               [{"cargo_id": p[CUOTA_MES]["id"], "descuento_pct": 10, "motivo_descuento": "Pago adelantado",
                 "autorizado_por": 1}], [{"metodo_pago_id": 1, "monto": 40500}])
    assert r.status_code == 201, r.text
    linea = r.json()["lineas"][0]
    assert linea["monto_nominal"] == 45000
    assert linea["monto_cobrado"] == 40500  # base para la liquidación a profesores
    assert linea["autorizado_por"] == "PRUEBA, Admin"
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert CUOTA_MES not in p2  # el descuento no deja saldo pendiente


def test_cargo_de_otro_socio_rechazado(client, h_secretario, socio):
    otro = client.post("/socios", json=datos_socio(dni="48111000"), headers=h_secretario).json()
    p, _ = pendientes(client, h_secretario, otro["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}],
               [{"metodo_pago_id": 1, "monto": 50000}])
    assert r.status_code == 422


def test_cargo_pagado_no_admite_segundo_cobro(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    linea = [{"cargo_id": p[SEGURO]["id"]}]
    assert cobrar(client, h_secretario, socio["id"], linea, [{"metodo_pago_id": 1, "monto": 50000}]).status_code == 201
    assert cobrar(client, h_secretario, socio["id"], linea, [{"metodo_pago_id": 1, "monto": 50000}]).status_code == 409


def test_secretario_anula_con_trazabilidad_y_bloquea_cobro(client, h_secretario, socio):
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    cuota = p[CUOTA_MES]["id"]
    r = client.post(f"/cargos/{cuota}/anular", json={"motivo": "Lesión"}, headers=h_secretario)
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
    cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"], "monto_nominal": 1000}],
           [{"metodo_pago_id": 1, "monto": 1000}])
    r = client.post(f"/cargos/{p[SEGURO]['id']}/anular", json={"motivo": "error"}, headers=h_admin)
    assert r.status_code == 409


def test_generacion_mensual_no_duplica_y_respeta_beca(client, h_admin, h_secretario, socio):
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
def sin_regla_seguro():
    s = get_settings()
    s.seguro_antes_que_cuota = False
    yield
    s.seguro_antes_que_cuota = True


def test_regla_del_seguro_se_puede_desactivar(client, h_secretario, socio, sin_regla_seguro):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[CUOTA_MES]["id"]}],
               [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 201


def test_configuracion_expone_la_regla(client, h_secretario):
    assert client.get("/configuracion", headers=h_secretario).json() == {"seguro_antes_que_cuota": True, "caja_exige_apertura": False,
                                                                                      "cuotas_en_orden": True}


def test_cuota_anulada_se_puede_volver_a_generar(client, h_secretario, socio):
    r = client.post("/cargos/cuota-adelantada", json={"socio_id": socio["id"], "periodo": "2027-02"}, headers=h_secretario)
    anulada = r.json()["id"]
    client.post(f"/cargos/{anulada}/anular", json={"motivo": "Generada por error"}, headers=h_secretario)
    r2 = client.post("/cargos/cuota-adelantada", json={"socio_id": socio["id"], "periodo": "2027-02"}, headers=h_secretario)
    assert r2.status_code == 200
    assert r2.json()["id"] != anulada and r2.json()["estado"] == "PENDIENTE"
    e = client.get(f"/socios/{socio['id']}/estado-cuenta", params={"anio": 2027}, headers=h_secretario).json()
    assert e["temporada"][1] == "D"  # la nueva cuota manda sobre la anulada


def test_anular_cobro_revierte_los_cargos(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}, {"cargo_id": p[CUOTA_MES]["id"]}],
               [{"metodo_pago_id": 1, "monto": 95000}])
    cobro_id = r.json()["cobro_id"]
    r = client.post(f"/cobros/{cobro_id}/anular", json={"motivo": "Se cobró al socio equivocado"}, headers=h_secretario)
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "ANULADO" and r.json()["anulado_por"] == "PRUEBA, Secretario"
    p2, e = pendientes(client, h_secretario, socio["id"])
    assert set(p2) == {SEGURO, CUOTA_MES} and p2[SEGURO]["saldo"] == 50000
    assert e["cobros"][0]["estado"] == "ANULADO"
    # se puede volver a cobrar y no se anula dos veces
    assert cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}],
                  [{"metodo_pago_id": 1, "monto": 50000}]).status_code == 201
    assert client.post(f"/cobros/{cobro_id}/anular", json={"motivo": "otra vez"}, headers=h_secretario).status_code == 409


def test_anular_un_cobro_de_un_pago_parcial_deja_el_resto(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    c1 = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"], "monto_nominal": 20000}],
                [{"metodo_pago_id": 1, "monto": 20000}]).json()["cobro_id"]
    cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"], "monto_nominal": 10000}],
           [{"metodo_pago_id": 1, "monto": 10000}])
    client.post(f"/cobros/{c1}/anular", json={"motivo": "error"}, headers=h_secretario)
    p2, _ = pendientes(client, h_secretario, socio["id"])
    assert p2[SEGURO]["estado"] == "PARCIAL" and p2[SEGURO]["monto_aplicado"] == 10000


def test_historial_muestra_conceptos(client, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}, {"cargo_id": p[CUOTA_MES]["id"]}],
           [{"metodo_pago_id": 1, "monto": 95000}])
    _, e = pendientes(client, h_secretario, socio["id"])
    assert e["cobros"][0]["conceptos"].startswith("Seguro único + Cuota ")


def test_encargado_de_pagos_no_anula_cobros(client, h_pagos, h_secretario, socio):
    p, _ = pendientes(client, h_secretario, socio["id"])
    c = cobrar(client, h_secretario, socio["id"], [{"cargo_id": p[SEGURO]["id"]}], [{"metodo_pago_id": 1, "monto": 50000}])
    assert client.post(f"/cobros/{c.json()['cobro_id']}/anular", json={"motivo": "x" * 5}, headers=h_pagos).status_code == 403


def test_las_cuotas_se_cobran_en_orden(client, h_secretario):
    hoy = date.today()
    ingreso = date(hoy.year - (hoy.month == 1), (hoy.month - 2) % 12 + 1, 1)  # mes anterior: dos cuotas
    socio = client.post("/socios", json=datos_socio(fecha_ingreso=ingreso.isoformat()), headers=h_secretario).json()
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    vieja, nueva = sorted((c for c in p.values() if c["tipo"] == "CUOTA"), key=lambda c: c["periodo"])

    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": nueva["id"]}], [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 422 and "en orden" in r.json()["detail"] and vieja["detalle"] in r.json()["detail"]
    # Tampoco con la anterior pagada solo en parte
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": vieja["id"], "monto_nominal": 10000},
                                                   {"cargo_id": nueva["id"]}], [{"metodo_pago_id": 1, "monto": 55000}])
    assert r.status_code == 422
    # Las dos juntas, completas: sí
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": vieja["id"]}, {"cargo_id": nueva["id"]}],
               [{"metodo_pago_id": 1, "monto": 90000}])
    assert r.status_code == 201, r.text


def test_cuota_anterior_anulada_no_bloquea(client, h_secretario):
    hoy = date.today()
    ingreso = date(hoy.year - (hoy.month == 1), (hoy.month - 2) % 12 + 1, 1)
    socio = client.post("/socios", json=datos_socio(fecha_ingreso=ingreso.isoformat()), headers=h_secretario).json()
    pagar_seguro(client, h_secretario, socio["id"])
    p, _ = pendientes(client, h_secretario, socio["id"])
    vieja, nueva = sorted((c for c in p.values() if c["tipo"] == "CUOTA"), key=lambda c: c["periodo"])
    client.post(f"/cargos/{vieja['id']}/anular", json={"motivo": "Lesión"}, headers=h_secretario)
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": nueva["id"]}], [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 201, r.text
