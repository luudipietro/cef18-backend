"""Módulo de reportes: seguros para la aseguradora, deudores, planilla por categoría, cuotas e ingresos por período
de cierre, histórico de liquidaciones, resumen de caja y egresos."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.aplicacion import reportes
from app.dominio import Arancel, Cobro
from tests.conftest import cobrar, datos_socio, pagar_seguro, pendientes
from tests.test_profesores import datos_profesor

HOY = date.today()
PERIODO = f"{HOY:%Y-%m}"


def alta(client, h, dni="45000001", **extra):
    r = client.post("/socios", json=datos_socio(dni=dni, **extra), headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def cargos(client, h, socio_id):
    p, _ = pendientes(client, h, socio_id)
    return p


def pagar_cargo(client, h, socio_id, cargo, pagos=None):
    r = cobrar(client, h, socio_id, [{"cargo_id": cargo["id"]}],
               pagos or [{"metodo_pago_id": 1, "monto": cargo["saldo"]}])
    assert r.status_code == 201, r.text
    return r.json()


def cuota_de(client, h, socio_id):
    return next(c for c in cargos(client, h, socio_id).values() if c["tipo"] == "CUOTA")


def a_otro_dia(db, cobro_id, dia: date):
    db.get(Cobro, cobro_id).fecha_hora = datetime.combine(dia, datetime.min.time(), UTC) + timedelta(hours=15)
    db.commit()


def get(client, h, url, **params):
    r = client.get(url, params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- seguros para la aseguradora

def test_seguro_en_cuotas_entra_al_pagar_la_primera_y_una_sola_vez(client, h_secretario):
    socio = alta(client, h_secretario, modalidad_seguro="CUOTAS")
    alta(client, h_secretario, dni="45000002")  # seguro sin pagar: no está asegurado
    rango = {"desde": HOY.isoformat(), "hasta": HOY.isoformat()}
    assert get(client, h_secretario, "/reportes/seguros", **rango) == []

    seguros = sorted((c for c in cargos(client, h_secretario, socio["id"]).values() if c["tipo"] == "SEGURO"),
                     key=lambda c: c["detalle"])
    pago = pagar_cargo(client, h_secretario, socio["id"], seguros[0])
    [fila] = get(client, h_secretario, "/reportes/seguros", **rango)
    assert (fila["apellido"], fila["dni"], fila["modalidad"], fila["estado_seguro"], fila["comprobante"]) == \
        ("Pérez", "45000001", "En cuotas", "1 de 2 cuotas", pago["numero"])

    pagar_cargo(client, h_secretario, socio["id"], seguros[1])
    [fila] = get(client, h_secretario, "/reportes/seguros", **rango)
    assert fila["estado_seguro"] == "Completo"
    # Fuera del rango no aparece
    ayer = (HOY - timedelta(days=1)).isoformat()
    assert get(client, h_secretario, "/reportes/seguros", desde=ayer, hasta=ayer) == []


def test_seguro_de_un_cobro_anulado_no_cuenta(client, h_secretario):
    socio = alta(client, h_secretario)
    seguro = next(c for c in cargos(client, h_secretario, socio["id"]).values() if c["tipo"] == "SEGURO")
    pago = pagar_cargo(client, h_secretario, socio["id"], seguro)
    r = client.post(f"/cobros/{pago['cobro_id']}/anular", json={"motivo": "Cargado por error"}, headers=h_secretario)
    assert r.status_code == 200, r.text
    assert get(client, h_secretario, "/reportes/seguros", desde=HOY.isoformat(), hasta=HOY.isoformat()) == []


def test_rango_de_fechas_invalido(client, h_secretario):
    r = client.get("/reportes/seguros", params={"desde": HOY.isoformat(), "hasta": (HOY - timedelta(days=1)).isoformat()},
                   headers=h_secretario)
    assert r.status_code == 422
    assert "posterior" in r.json()["detail"]


# ---------------------------------------------------------------- deudores

def test_corte_de_la_deuda_el_dia_16():
    assert reportes.corte_deuda(date(2026, 12, 15)) == "2026-11"
    assert reportes.corte_deuda(date(2026, 12, 16)) == "2026-12"
    assert reportes.corte_deuda(date(2026, 1, 10)) == "2025-12"


@pytest.mark.parametrize("dia, debe_la_cuota", [(10, False), (20, True)])
def test_deudores_cuenta_la_cuota_del_mes_desde_el_16(client, h_secretario, monkeypatch, dia, debe_la_cuota):
    monkeypatch.setattr(reportes, "hoy_club", lambda: HOY.replace(day=dia))
    socio = alta(client, h_secretario)             # cuota del mes pendiente, seguro pago
    pagar_seguro(client, h_secretario, socio["id"])
    sin_seguro = alta(client, h_secretario, dni="45000002", nombre="Juan")  # debe el seguro (y la cuota)

    r = get(client, h_secretario, "/reportes/deudores")
    assert r["corte"] == (PERIODO if debe_la_cuota else reportes._mes_anterior(HOY))
    filas = {f["socio_id"]: f for f in r["filas"]}
    assert (socio["id"] in filas) is debe_la_cuota
    assert filas[sin_seguro["id"]]["deuda_seguro"] == 50000
    if debe_la_cuota:
        f = filas[socio["id"]]
        assert (f["meses"], f["cantidad_cuotas"], f["deuda_cuotas"], f["total"]) == ([PERIODO], 1, 45000, 45000)
        assert f["adulto_nombre"] == "Ana Pérez"
    # «2 cuotas o más» deja afuera a los que deben una sola o solo el seguro
    assert get(client, h_secretario, "/reportes/deudores", minimo_cuotas=2)["filas"] == []


def test_deudores_por_categoria_y_sin_los_de_baja(client, h_secretario, h_admin, monkeypatch):
    monkeypatch.setattr(reportes, "hoy_club", lambda: HOY.replace(day=20))
    alta(client, h_secretario, categoria_id=2)
    baja = alta(client, h_secretario, dni="45000002")
    assert client.delete(f"/socios/{baja['id']}", headers=h_admin).status_code in (200, 204)
    assert [f["categoria"] for f in get(client, h_secretario, "/reportes/deudores")["filas"]] == ["Cat. 2015"]
    assert get(client, h_secretario, "/reportes/deudores", categoria_id=1)["filas"] == []


# ---------------------------------------------------------------- planilla por categoría

def test_planilla_por_categoria_con_temporada_y_seguro(client, h_secretario):
    socio = alta(client, h_secretario)
    pagar_seguro(client, h_secretario, socio["id"])
    alta(client, h_secretario, dni="45000002", categoria_id=2)
    filas = get(client, h_secretario, "/reportes/planilla-categorias")
    assert [f["categoria"] for f in filas] == ["Cat. 2014", "Cat. 2015"]
    f = filas[0]
    assert f["temporada"][HOY.month - 1] == "D" and (f["seguro_pagadas"], f["seguro_cuotas"]) == (1, 1)
    assert [x["categoria"] for x in get(client, h_secretario, "/reportes/planilla-categorias", categoria_id=2)] == \
        ["Cat. 2015"]
    # Otro año: todos los meses «a generar»
    [x] = get(client, h_secretario, "/reportes/planilla-categorias", categoria_id=1, anio=HOY.year - 1)
    assert x["temporada"] == "F" * 12


# ---------------------------------------------------------------- por período de cierre

@pytest.fixture
def dos_periodos(client, db, h_secretario, h_pagos, h_admin):
    """Un cierre el 15 del mes pasado (cerrado, con un adelanto de $ 2.000) y el período en curso.

    Antes del cierre: una cuota Completa ($ 45.000). En curso: otra cuota Completa y dos seguros ($ 50.000 c/u),
    uno de ellos por transferencia.
    """
    db.get(Arancel, 1).monto_profesor = Decimal(5000)
    db.commit()
    cierre = (HOY.replace(day=1) - timedelta(days=1)).replace(day=15)
    uno = alta(client, h_secretario)
    dos = alta(client, h_secretario, dni="45000002")
    pagar_seguro(client, h_secretario, uno["id"])
    seguro = next(c for c in cargos(client, h_secretario, dos["id"]).values() if c["tipo"] == "SEGURO")
    pagar_cargo(client, h_secretario, dos["id"], seguro, [{"metodo_pago_id": 2, "monto": 50000}])
    vieja = pagar_cargo(client, h_secretario, uno["id"], cuota_de(client, h_secretario, uno["id"]))
    a_otro_dia(db, vieja["cobro_id"], cierre - timedelta(days=5))
    pagar_cargo(client, h_secretario, dos["id"], cuota_de(client, h_secretario, dos["id"]))

    profe = client.post("/profesores", json=datos_profesor(), headers=h_admin).json()
    r = client.post("/caja/egresos", json={"concepto": "ADELANTO", "monto": 2000, "profesor_id": profe["id"],
                                           "fecha": (cierre - timedelta(days=1)).isoformat()}, headers=h_secretario)
    assert r.status_code == 201, r.text
    liq = client.post("/liquidaciones", json={"periodo": f"{cierre:%Y-%m}", "fecha_hasta": cierre.isoformat()},
                      headers=h_pagos).json()
    assert client.post(f"/liquidaciones/{liq['id']}/cerrar", headers=h_pagos).status_code == 200
    return cierre


def test_periodos_de_cierre(client, h_pagos, dos_periodos):
    cierre = dos_periodos
    anterior, actual = get(client, h_pagos, "/reportes/periodos")
    assert (anterior["clave"], anterior["hasta"], anterior["estado"]) == (f"{cierre:%Y-%m}", cierre.isoformat(), "CERRADA")
    assert (actual["clave"], actual["desde"], actual["hasta"], actual["estado"]) == \
        (PERIODO, (cierre + timedelta(days=1)).isoformat(), HOY.isoformat(), "EN_CURSO")


def rango_amplio(cierre: date) -> dict:
    return {"desde": (cierre - timedelta(days=60)).isoformat(), "hasta": HOY.isoformat()}


def test_cuotas_cobradas_por_periodo_de_cierre(client, h_pagos, dos_periodos):
    r = get(client, h_pagos, "/reportes/cuotas", **rango_amplio(dos_periodos))
    anterior, actual = r["periodos"]
    assert [p["clave"] for p in r["periodos"]] == [f"{dos_periodos:%Y-%m}", PERIODO]
    # El primer período se estira hasta el «desde» elegido: no queda afuera ningún cobro del rango
    assert (anterior["desde"], anterior["hasta"], actual["hasta"]) == \
        ((dos_periodos - timedelta(days=60)).isoformat(), dos_periodos.isoformat(), HOY.isoformat())
    assert r["filas"] == [{"categoria": "Cat. 2014", "valores": [{"cantidad": 1, "importe": 45000},
                                                                 {"cantidad": 1, "importe": 45000}]}]
    # Solo el período en curso
    solo = get(client, h_pagos, "/reportes/cuotas", desde=(dos_periodos + timedelta(days=1)).isoformat(),
               hasta=HOY.isoformat())
    assert solo["filas"][0]["valores"] == [{"cantidad": 1, "importe": 45000}]


def test_cuotas_por_mes_o_todo_el_rango(client, h_pagos, dos_periodos):
    por_mes = get(client, h_pagos, "/reportes/cuotas", agrupar="mes", **rango_amplio(dos_periodos))
    claves = [p["clave"] for p in por_mes["periodos"]]
    assert claves[-1] == PERIODO and por_mes["periodos"][0]["desde"] == rango_amplio(dos_periodos)["desde"]
    cantidades = dict(zip(claves, (v["cantidad"] for v in por_mes["filas"][0]["valores"])))
    assert cantidades[f"{dos_periodos:%Y-%m}"] == 1 and cantidades[PERIODO] == 1 and sum(cantidades.values()) == 2
    total = get(client, h_pagos, "/reportes/cuotas", agrupar="total", **rango_amplio(dos_periodos))
    assert total["filas"][0]["valores"] == [{"cantidad": 2, "importe": 90000}]
    r = client.get("/reportes/cuotas", params={"agrupar": "semana", **rango_amplio(dos_periodos)}, headers=h_pagos)
    assert r.status_code == 422


def test_ingresos_por_periodo_y_forma_de_pago(client, h_pagos, dos_periodos):
    r = get(client, h_pagos, "/reportes/ingresos", **rango_amplio(dos_periodos))
    assert r["metodos"] == ["Efectivo", "Transferencia"]
    anterior, actual = r["filas"]
    assert (anterior["cuotas"], anterior["seguros"], anterior["metodos"], anterior["total"]) == \
        (45000, 0, [45000, 0], 45000)
    assert (actual["cuotas"], actual["seguros"], actual["metodos"], actual["total"]) == \
        (45000, 100000, [95000, 50000], 145000)
    [todo] = get(client, h_pagos, "/reportes/ingresos", agrupar="total", **rango_amplio(dos_periodos))["filas"]
    assert (todo["cuotas"], todo["seguros"], todo["total"]) == (90000, 100000, 190000)


def test_historico_de_liquidaciones_por_dia_de_cierre(client, h_pagos, dos_periodos):
    r = get(client, h_pagos, "/reportes/liquidaciones", **rango_amplio(dos_periodos))
    [liq] = r["liquidaciones"]
    assert (liq["clave"], liq["total"], liq["adelantos"], liq["neto"]) == (f"{dos_periodos:%Y-%m}", 5000, 2000, 3000)
    assert r["filas"] == [{"categoria": "Cat. 2014", "valores": [{"cantidad": 1, "importe": 5000}]}]
    # Los adelantos descontados, por profesor
    [adelanto] = r["adelantos"]
    assert adelanto["profesor"] == "GÓMEZ, Raúl"
    assert adelanto["valores"] == [{"cantidad": 1, "importe": 2000}]
    # Con el «desde» después del día de cierre ya no entra; con el «hasta» justo en el día de cierre, sí
    despues = {"desde": (dos_periodos + timedelta(days=1)).isoformat(), "hasta": HOY.isoformat()}
    assert get(client, h_pagos, "/reportes/liquidaciones", **despues)["liquidaciones"] == []
    justo = {"desde": dos_periodos.isoformat(), "hasta": dos_periodos.isoformat()}
    assert len(get(client, h_pagos, "/reportes/liquidaciones", **justo)["liquidaciones"]) == 1


# ---------------------------------------------------------------- caja

def test_resumen_de_caja_y_egresos(client, h_secretario, h_pagos):
    assert client.post("/caja/abrir", json={"fondo_inicial": 20000}, headers=h_secretario).status_code == 201
    socio = alta(client, h_secretario)
    seguro = next(c for c in cargos(client, h_secretario, socio["id"]).values() if c["tipo"] == "SEGURO")
    pagar_cargo(client, h_secretario, socio["id"], seguro,
                [{"metodo_pago_id": 1, "monto": 30000}, {"metodo_pago_id": 2, "monto": 20000}])
    for monto, detalle in ((3000, "Pelotas"), (1000, "Error")):
        r = client.post("/caja/egresos", json={"concepto": "GASTO", "monto": monto, "detalle": detalle},
                        headers=h_secretario)
        assert r.status_code == 201, r.text
    anulado = next(m for m in r.json()["movimientos"] if m.get("detalle") == "Error")
    client.post(f"/caja/egresos/{anulado['id']}/anular", json={"motivo": "Cargado dos veces"}, headers=h_secretario)
    r = client.post(f"/caja/{HOY.isoformat()}/cerrar", json={"efectivo_contado": 47000}, headers=h_secretario)
    assert r.status_code == 200, r.text

    rango = {"desde": (HOY - timedelta(days=3)).isoformat(), "hasta": HOY.isoformat()}
    [dia] = get(client, h_pagos, "/reportes/caja", **rango)
    assert (dia["estado"], dia["fondo_inicial"], dia["ingresos"], dia["otros_medios"], dia["egresos"], dia["saldo"],
            dia["efectivo_contado"], dia["diferencia"], dia["cambio_despues_del_cierre"]) == \
        ("CERRADA", 20000, 30000, 20000, 3000, 47000, 47000, 0, False)

    vigentes = get(client, h_pagos, "/reportes/egresos", **rango)
    assert [(e["concepto_texto"], e["detalle"], e["monto"]) for e in vigentes] == [("Gasto", "Pelotas", 3000)]
    todos = get(client, h_pagos, "/reportes/egresos", incluir_anulados=True, **rango)
    assert [e["estado"] for e in todos] == ["VIGENTE", "ANULADO"]
    assert get(client, h_pagos, "/reportes/egresos", concepto="ADELANTO", **rango) == []

    # Un egreso olvidado cargado después del cierre se marca en el resumen
    r = client.post("/caja/egresos", json={"concepto": "GASTO", "monto": 500, "detalle": "Agua"}, headers=h_secretario)
    assert r.status_code == 201, r.text
    [dia] = get(client, h_pagos, "/reportes/caja", **rango)
    assert (dia["egresos"], dia["diferencia"], dia["cambio_despues_del_cierre"]) == (3500, 500, True)


# ---------------------------------------------------------------- permisos

def test_permisos_de_reportes(client, h_secretario, h_pagos, h_admin):
    rango = {"desde": HOY.isoformat(), "hasta": HOY.isoformat()}
    de_socios = [("/reportes/seguros", rango), ("/reportes/deudores", {}), ("/reportes/planilla-categorias", {})]
    de_plata = [("/reportes/periodos", {}), ("/reportes/cuotas", rango), ("/reportes/ingresos", rango),
                ("/reportes/liquidaciones", rango), ("/reportes/caja", rango), ("/reportes/egresos", rango)]
    for url, params in de_socios:
        for h in (h_secretario, h_pagos, h_admin):
            assert client.get(url, params=params, headers=h).status_code == 200, url
    for url, params in de_plata:
        assert client.get(url, params=params, headers=h_secretario).status_code == 403, url
        for h in (h_pagos, h_admin):
            assert client.get(url, params=params, headers=h).status_code == 200, url
    assert client.get("/reportes/deudores").status_code == 401
