"""Liquidación del pago a profesores (regla 10). Montos por cuota del escenario: Completa $ 5.000, 2 Hermanos
$ 4.000, Beca $ 0. Valor de las cuotas: Completa $ 45.000, 2 Hermanos $ 40.000."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.dominio import Arancel, Cobro
from tests.conftest import cobrar, datos_socio, pagar_seguro, pendientes

HOY = date.today()
PERIODO = f"{HOY:%Y-%m}"


@pytest.fixture(autouse=True)
def montos_por_cuota(db):
    for arancel_id, monto in ((1, 5000), (2, 0), (3, 4000)):
        db.get(Arancel, arancel_id).monto_profesor = Decimal(monto)
    db.commit()


def socio_con_cuota(client, h, dni="45000001", **extra):
    """Socio con el seguro pago y la cuota del mes pendiente. Devuelve (socio, cuota)."""
    r = client.post("/socios", json=datos_socio(dni=dni, **extra), headers=h)
    assert r.status_code == 201, r.text
    socio = r.json()
    pagar_seguro(client, h, socio["id"])
    p, _ = pendientes(client, h, socio["id"])
    return socio, next(c for c in p.values() if c["tipo"] == "CUOTA")


def pagar(client, h, socio, cuota, monto_nominal=None, descuento_pct=0):
    linea = {"cargo_id": cuota["id"]}
    if monto_nominal is not None:
        linea["monto_nominal"] = monto_nominal
    if descuento_pct:
        linea.update(descuento_pct=descuento_pct, motivo_descuento="Prueba", autorizado_por=1)
    nominal = monto_nominal or cuota["saldo"]
    total = nominal - nominal * descuento_pct / 100
    r = cobrar(client, h, socio["id"], [linea], [{"metodo_pago_id": 1, "monto": total}])
    assert r.status_code == 201, r.text
    return r.json()


def generar(client, h, periodo=PERIODO, fecha_hasta=HOY):
    return client.post("/liquidaciones", json={"periodo": periodo, "fecha_hasta": fecha_hasta.isoformat()},
                       headers=h)


def liquidar(client, h, **kw):
    r = generar(client, h, **kw)
    assert r.status_code == 201, r.text
    return r.json()


def cerrar(client, h, liq):
    r = client.post(f"/liquidaciones/{liq['id']}/cerrar", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def lineas(liq):
    """{(categoría, arancel): (cuotas, bruto, descuento, importe)}"""
    return {(c["categoria"], l["arancel"]): (l["cantidad_cuotas"], l["importe_bruto"], l["descuento"], l["importe"])
            for c in liq["categorias"] for l in c["lineas"]}


def mes_anterior(d: date) -> date:
    return (d.replace(day=1) - timedelta(days=1)).replace(day=15)


def test_liquida_por_categoria_y_tipo_de_cuota(client, h_secretario, h_admin, h_pagos):
    a, ca = socio_con_cuota(client, h_secretario, "45000001")                            # Cat. 2014, Completa
    b, cb = socio_con_cuota(client, h_secretario, "45000002", arancel_id=3)              # Cat. 2014, 2 Hermanos
    c, cc = socio_con_cuota(client, h_secretario, "45000003", categoria_id=2)            # Cat. 2015, Completa
    for socio, cuota in ((a, ca), (b, cb), (c, cc)):
        pagar(client, h_secretario, socio, cuota)
    prof = client.post("/profesores", json={"dni": "27111222", "nombre": "Raúl", "apellido": "Gómez"},
                       headers=h_admin).json()
    client.post(f"/profesores/{prof['id']}/categorias", json={"categoria_id": 1}, headers=h_admin)

    liq = liquidar(client, h_pagos)
    assert liq["estado"] == "BORRADOR"
    assert lineas(liq) == {("Cat. 2014", "Completa"): (1, 5000, 0, 5000),
                           ("Cat. 2014", "2 Hermanos"): (1, 4000, 0, 4000),
                           ("Cat. 2015", "Completa"): (1, 5000, 0, 5000)}
    por_cat = {x["categoria"]: x for x in liq["categorias"]}
    assert (por_cat["Cat. 2014"]["importe"], por_cat["Cat. 2014"]["profesores"]) == (9000, ["GÓMEZ, Raúl"])
    assert por_cat["Cat. 2015"]["profesores"] == []          # sin profesor: el monto igual aparece
    assert any("sin profesor" in a for a in liq["advertencias"])
    assert (liq["total"], liq["cantidad_cuotas"]) == (14000, 3)


def test_el_descuento_se_refleja(client, h_secretario, h_pagos):
    socio, cuota = socio_con_cuota(client, h_secretario)
    pagar(client, h_secretario, socio, cuota, descuento_pct=50)
    liq = liquidar(client, h_pagos)
    assert lineas(liq) == {("Cat. 2014", "Completa"): (1, 5000, 2500, 2500)}
    assert liq["categorias"][0]["lineas"][0]["total_cobrado"] == 22500


def test_cuota_pagada_en_partes_entra_entera_cuando_se_completa(client, h_secretario, h_pagos):
    socio, cuota = socio_con_cuota(client, h_secretario)
    pagar(client, h_secretario, socio, cuota, monto_nominal=20000)
    liq = liquidar(client, h_pagos)
    assert liq["cantidad_cuotas"] == 0                       # PARCIAL: todavía no entra
    pagar(client, h_secretario, socio, cuota, monto_nominal=25000)
    r = client.post(f"/liquidaciones/{liq['id']}/recalcular", headers=h_pagos)
    assert r.status_code == 200, r.text
    assert lineas(r.json()) == {("Cat. 2014", "Completa"): (1, 5000, 0, 5000)}


def test_partes_en_periodos_distintos_entra_en_el_de_la_ultima(client, h_secretario, h_pagos, db):
    socio, cuota = socio_con_cuota(client, h_secretario)
    primera = pagar(client, h_secretario, socio, cuota, monto_nominal=20000)
    cierre_anterior = mes_anterior(HOY)
    db.get(Cobro, primera["cobro_id"]).fecha_hora = datetime.combine(cierre_anterior - timedelta(days=5),
                                                                     datetime.min.time(), UTC) + timedelta(hours=15)
    db.commit()
    anterior = liquidar(client, h_pagos, periodo=f"{cierre_anterior:%Y-%m}", fecha_hasta=cierre_anterior)
    assert anterior["cantidad_cuotas"] == 0
    cerrar(client, h_pagos, anterior)

    pagar(client, h_secretario, socio, cuota, monto_nominal=25000)
    actual = liquidar(client, h_pagos)
    assert lineas(actual) == {("Cat. 2014", "Completa"): (1, 5000, 0, 5000)}
    assert actual["fecha_desde"] == (cierre_anterior + timedelta(days=1)).isoformat()


def test_no_entran_seguros_becas_ni_cobros_anulados(client, h_secretario, h_pagos):
    becado = client.post("/socios", json=datos_socio(dni="45000001", arancel_id=2), headers=h_secretario)
    assert becado.status_code == 201                                             # su cuota de $ 0 nace PAGADA
    socio, cuota = socio_con_cuota(client, h_secretario, "45000002")             # seguro pagado
    cobro = pagar(client, h_secretario, socio, cuota)
    r = client.post(f"/cobros/{cobro['cobro_id']}/anular", json={"motivo": "Error de carga"}, headers=h_secretario)
    assert r.status_code == 200, r.text
    assert liquidar(client, h_pagos)["cantidad_cuotas"] == 0


def test_cobro_posterior_al_dia_de_cierre_queda_afuera(client, h_secretario, h_pagos):
    socio, cuota = socio_con_cuota(client, h_secretario)
    pagar(client, h_secretario, socio, cuota)
    liq = liquidar(client, h_pagos, fecha_hasta=HOY - timedelta(days=1))
    assert liq["cantidad_cuotas"] == 0


def test_se_liquida_con_el_arancel_de_la_cuota_y_la_categoria_actual(client, h_secretario, h_pagos):
    datos = datos_socio(dni="45000001")
    socio, cuota = socio_con_cuota(client, h_secretario, "45000001")
    pagar(client, h_secretario, socio, cuota)
    r = client.put(f"/socios/{socio['id']}", json={**datos, "arancel_id": 3, "categoria_id": 2},
                   headers=h_secretario)
    assert r.status_code == 200, r.text
    # La cuota se cobró como Completa: vale $ 5.000 aunque el socio ahora sea 2 Hermanos;
    # la categoría es la del socio al liquidar.
    assert lineas(liquidar(client, h_pagos)) == {("Cat. 2015", "Completa"): (1, 5000, 0, 5000)}


def test_un_periodo_no_se_liquida_dos_veces(client, h_pagos):
    liq = liquidar(client, h_pagos)
    r = generar(client, h_pagos)
    assert r.status_code == 409 and "Ya existe" in r.json()["detail"]
    client.post(f"/liquidaciones/{liq['id']}/anular", json={"motivo": "Se rehace"}, headers=h_pagos)
    assert generar(client, h_pagos).status_code == 201


def test_hay_un_solo_borrador_a_la_vez(client, h_pagos):
    liquidar(client, h_pagos, periodo=f"{mes_anterior(HOY):%Y-%m}", fecha_hasta=mes_anterior(HOY))
    r = generar(client, h_pagos)
    assert r.status_code == 409 and "borrador" in r.json()["detail"]


def test_al_cerrar_se_marcan_y_no_se_vuelven_a_liquidar(client, h_secretario, h_pagos):
    socio, cuota = socio_con_cuota(client, h_secretario)
    pagar(client, h_secretario, socio, cuota)
    cerrada = cerrar(client, h_pagos, liquidar(client, h_pagos))
    assert (cerrada["estado"], cerrada["cerrada_por"], cerrada["total"]) == ("CERRADA", "PRUEBA, Pagos", 5000)
    cuotas = client.get(f"/liquidaciones/{cerrada['id']}/cuotas", headers=h_pagos).json()
    assert [(c["cargo_id"], c["importe"]) for c in cuotas] == [(cuota["id"], 5000)]
    siguiente_mes = (HOY.replace(day=28) + timedelta(days=5)).replace(day=15)
    siguiente = liquidar(client, h_pagos, periodo=f"{siguiente_mes:%Y-%m}", fecha_hasta=siguiente_mes)
    assert siguiente["cantidad_cuotas"] == 0


def test_una_liquidacion_cerrada_no_se_modifica(client, h_pagos):
    cerrada = cerrar(client, h_pagos, liquidar(client, h_pagos))
    r = client.post(f"/liquidaciones/{cerrada['id']}/recalcular", headers=h_pagos)
    assert r.status_code == 409
    assert client.post(f"/liquidaciones/{cerrada['id']}/cerrar", headers=h_pagos).status_code == 409


def test_no_se_cierra_antes_del_dia_de_cierre(client, h_pagos):
    liq = liquidar(client, h_pagos, fecha_hasta=HOY + timedelta(days=1))
    r = client.post(f"/liquidaciones/{liq['id']}/cerrar", headers=h_pagos)
    assert r.status_code == 409 and "día de cierre" in r.json()["detail"]


def test_anular_libera_las_cuotas(client, h_secretario, h_pagos):
    socio, cuota = socio_con_cuota(client, h_secretario)
    pagar(client, h_secretario, socio, cuota)
    cerrada = cerrar(client, h_pagos, liquidar(client, h_pagos))
    r = client.post(f"/liquidaciones/{cerrada['id']}/anular", json={"motivo": "Monto mal cargado"}, headers=h_pagos)
    assert r.status_code == 200, r.text
    assert (r.json()["estado"], r.json()["motivo_anulacion"]) == ("ANULADA", "Monto mal cargado")
    assert liquidar(client, h_pagos)["cantidad_cuotas"] == 1


def test_no_se_anula_el_cobro_de_una_cuota_liquidada(client, h_secretario, h_pagos):
    socio, cuota = socio_con_cuota(client, h_secretario)
    cobro = pagar(client, h_secretario, socio, cuota)
    cerrada = cerrar(client, h_pagos, liquidar(client, h_pagos))
    r = client.post(f"/cobros/{cobro['cobro_id']}/anular", json={"motivo": "Error"}, headers=h_secretario)
    assert r.status_code == 409 and "liquidadas" in r.json()["detail"]
    client.post(f"/liquidaciones/{cerrada['id']}/anular", json={"motivo": "Se rehace"}, headers=h_pagos)
    r = client.post(f"/cobros/{cobro['cobro_id']}/anular", json={"motivo": "Error"}, headers=h_secretario)
    assert r.status_code == 200, r.text


def test_el_monto_por_cuota_queda_fijo_en_la_liquidacion(client, h_secretario, h_pagos, db):
    socio, cuota = socio_con_cuota(client, h_secretario)
    pagar(client, h_secretario, socio, cuota)
    cerrada = cerrar(client, h_pagos, liquidar(client, h_pagos))
    db.get(Arancel, 1).monto_profesor = Decimal(6000)
    db.commit()
    otra_vez = client.get(f"/liquidaciones/{cerrada['id']}", headers=h_pagos).json()
    assert otra_vez["total"] == 5000


def test_permisos_de_liquidaciones(client, h_secretario, h_admin, h_pagos):
    assert client.get("/liquidaciones", headers=h_secretario).status_code == 403
    assert generar(client, h_secretario).status_code == 403
    assert generar(client, h_admin).status_code == 201
    assert [l["periodo"] for l in client.get("/liquidaciones", headers=h_pagos).json()] == [PERIODO]


def test_liquidacion_desde_hasta_y_aviso_de_cuotas_afuera(client, h_secretario, h_pagos):
    s1, c1 = socio_con_cuota(client, h_secretario, dni="45000001")
    s2, c2 = socio_con_cuota(client, h_secretario, dni="45000002")
    viejo = pagar(client, h_secretario, s1, c1)
    pagar(client, h_secretario, s2, c2)
    r = client.post(f"/cobros/{viejo['cobro_id']}/fecha",
                    json={"fecha_hora": f"{HOY - timedelta(days=10)}T10:00:00", "motivo": "Pagó antes"},
                    headers=h_secretario)
    assert r.status_code == 200, r.text

    r = client.post("/liquidaciones", json={"periodo": PERIODO, "fecha_desde": (HOY - timedelta(days=5)).isoformat(),
                                            "fecha_hasta": HOY.isoformat()}, headers=h_pagos)
    assert r.status_code == 201, r.text
    liq = r.json()
    assert liq["fecha_desde"] == (HOY - timedelta(days=5)).isoformat() and liq["cantidad_cuotas"] == 1
    assert any("Quedan 1 cuota pagada antes del" in a for a in liq["advertencias"])
    cuotas = client.get(f"/liquidaciones/{liq['id']}/cuotas", headers=h_pagos).json()
    assert [c["socio_id"] for c in cuotas] == [s2["id"]]


def test_el_desde_no_puede_ser_posterior_al_cierre(client, h_pagos):
    r = client.post("/liquidaciones", json={"periodo": PERIODO, "fecha_desde": HOY.isoformat(),
                                            "fecha_hasta": (HOY - timedelta(days=1)).isoformat()}, headers=h_pagos)
    assert r.status_code == 422 and "posterior" in r.json()["detail"]


def test_no_se_cambia_la_fecha_de_un_cobro_liquidado(client, h_secretario, h_pagos):
    s, c = socio_con_cuota(client, h_secretario)
    cobro = pagar(client, h_secretario, s, c)
    cerrar(client, h_pagos, liquidar(client, h_pagos))
    r = client.post(f"/cobros/{cobro['cobro_id']}/fecha",
                    json={"fecha_hora": f"{HOY - timedelta(days=1)}T10:00:00", "motivo": "Prueba"},
                    headers=h_secretario)
    assert r.status_code == 409 and "liquidadas" in r.json()["detail"]
