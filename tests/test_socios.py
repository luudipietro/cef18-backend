from datetime import date

from tests.conftest import datos_socio


def test_alta_genera_seguro_y_cuota_del_mes(client, h_secretario, socio):
    e = client.get(f"/socios/{socio['id']}/estado-cuenta", headers=h_secretario).json()
    tipos = sorted(c["tipo"] for c in e["pendientes"])
    assert tipos == ["CUOTA", "SEGURO"]
    cuota = next(c for c in e["pendientes"] if c["tipo"] == "CUOTA")
    assert cuota["monto_total"] == 45000  # monto del arancel "Completa"
    assert cuota["periodo"] == f"{date.today():%Y-%m}"
    assert e["deuda"] == 45000 + 50000
    assert e["temporada"][date.today().month - 1] == "D"


def test_alta_con_seguro_en_cuotas_genera_dos_cargos(client, h_secretario):
    r = client.post("/socios", json=datos_socio(modalidad_seguro="CUOTAS"), headers=h_secretario)
    e = client.get(f"/socios/{r.json()['id']}/estado-cuenta", headers=h_secretario).json()
    seguros = [c for c in e["pendientes"] if c["tipo"] == "SEGURO"]
    assert [c["monto_total"] for c in seguros] == [30000, 30000]


def test_numero_de_socio_correlativo(client, h_secretario, socio):
    r = client.post("/socios", json=datos_socio(dni="45999888", nombre="Julián"), headers=h_secretario)
    assert r.json()["numero_socio"] == socio["numero_socio"] + 1


def test_dni_duplicado_rechazado(client, h_secretario, socio):
    r = client.post("/socios", json=datos_socio(), headers=h_secretario)
    assert r.status_code == 409
    assert "Ya existe un socio" in r.json()["detail"]


def test_dni_con_puntos_se_normaliza_y_letras_se_rechazan(client, h_secretario):
    r = client.post("/socios", json=datos_socio(dni="46.111.222"), headers=h_secretario)
    assert r.json()["dni"] == "46111222"
    assert client.post("/socios", json=datos_socio(dni="ABC123"), headers=h_secretario).status_code == 422


def test_busqueda_por_apellido_y_por_dni(client, h_secretario, socio):
    client.post("/socios", json=datos_socio(dni="47000111", nombre="Sofía", apellido="Peralta"),
                headers=h_secretario)
    por_apellido = client.get("/socios", params={"q": "pére"}, headers=h_secretario).json()
    assert [s["apellido"] for s in por_apellido] == ["Pérez"]
    sin_tilde = client.get("/socios", params={"q": "PEREZ tom"}, headers=h_secretario).json()
    assert [s["nombre"] for s in sin_tilde] == ["Tomás"]
    assert len(client.get("/socios", params={"q": "pe"}, headers=h_secretario).json()) == 2
    por_dni = client.get("/socios", params={"q": "4512"}, headers=h_secretario).json()
    assert [s["dni"] for s in por_dni] == ["45123456"]
    assert por_dni[0]["deuda"] == 95000
    assert len(por_dni[0]["temporada"]) == 12


def test_modificacion_cambia_arancel(client, h_secretario, socio):
    r = client.put(f"/socios/{socio['id']}", json=datos_socio(arancel_id=2, telefono="381 444"),
                   headers=h_secretario)
    assert r.status_code == 200
    assert r.json()["arancel"]["nombre"] == "Beca"
    assert r.json()["telefono"] == "381 444"


def test_baja_logica_conserva_historial_y_oculta_de_busqueda(client, h_secretario, socio):
    r = client.delete(f"/socios/{socio['id']}", headers=h_secretario)
    assert r.json()["activo"] is False
    assert client.get("/socios", params={"q": "Pérez"}, headers=h_secretario).json() == []
    inactivos = client.get("/socios", params={"q": "Pérez", "activos": False}, headers=h_secretario).json()
    assert len(inactivos) == 1
    e = client.get(f"/socios/{socio['id']}/estado-cuenta", headers=h_secretario).json()
    assert len(e["cargos"]) == 2


def test_alta_con_ingreso_anterior_genera_cuotas_hasta_el_mes_actual(client, h_secretario):
    hoy = date.today()
    ingreso = date(hoy.year, 7, 15) if hoy.month >= 7 else date(hoy.year - 1, 7, 15)
    r = client.post("/socios", json=datos_socio(fecha_ingreso=ingreso.isoformat()), headers=h_secretario)
    e = client.get(f"/socios/{r.json()['id']}/estado-cuenta", params={"anio": ingreso.year},
                   headers=h_secretario).json()
    cuotas = sorted(c["periodo"] for c in e["cargos"] if c["tipo"] == "CUOTA")
    esperados = (hoy.year - ingreso.year) * 12 + hoy.month - ingreso.month + 1
    assert len(cuotas) == esperados
    assert cuotas[0] == f"{ingreso:%Y-%m}" and cuotas[-1] == f"{hoy:%Y-%m}"
    assert e["temporada"][:6] == "FFFFFF"  # antes del ingreso no hay cuotas


def test_alta_con_ingreso_futuro_genera_solo_ese_mes(client, h_secretario):
    r = client.post("/socios", json=datos_socio(fecha_ingreso=f"{date.today().year + 1}-03-01"), headers=h_secretario)
    e = client.get(f"/socios/{r.json()['id']}/estado-cuenta", headers=h_secretario).json()
    assert [c["periodo"] for c in e["cargos"] if c["tipo"] == "CUOTA"] == [f"{date.today().year + 1}-03"]


def test_estado_del_seguro_en_busqueda(client, h_secretario):
    client.post("/socios", json=datos_socio(modalidad_seguro="CUOTAS"), headers=h_secretario)
    s = client.get("/socios", params={"q": "45123456"}, headers=h_secretario).json()[0]
    assert (s["seguro_pagadas"], s["seguro_cuotas"]) == (0, 2)  # sin seguro


def test_cambiar_modalidad_del_seguro_sin_pagos(client, h_secretario, socio):
    datos = datos_socio(modalidad_seguro="CUOTAS")
    r = client.put(f"/socios/{socio['id']}", json=datos, headers=h_secretario)
    assert r.status_code == 200, r.text
    assert r.json()["modalidad_seguro"] == "CUOTAS"
    e = client.get(f"/socios/{socio['id']}/estado-cuenta", headers=h_secretario).json()
    vigentes = [c["detalle"] for c in e["pendientes"] if c["tipo"] == "SEGURO"]
    assert vigentes == ["Seguro anual · cuota 1/2", "Seguro anual · cuota 2/2"]
    anulado = next(c for c in e["cargos"] if c["detalle"] == "Seguro anual · pago único")
    assert anulado["estado"] == "ANULADO" and "modalidad" in anulado["motivo_anulacion"]


def test_no_se_cambia_la_modalidad_si_el_seguro_tiene_pagos(client, h_secretario, socio):
    from tests.conftest import pagar_seguro
    pagar_seguro(client, h_secretario, socio["id"])
    r = client.put(f"/socios/{socio['id']}", json=datos_socio(modalidad_seguro="CUOTAS"), headers=h_secretario)
    assert r.status_code == 409
    assert "anulá el cobro" in r.json()["detail"]


def test_orden_por_categoria(client, h_secretario):
    client.post("/socios", json=datos_socio(dni="41000001", apellido="Aguirre", categoria_id=2), headers=h_secretario)
    client.post("/socios", json=datos_socio(dni="41000002", apellido="Zárate", categoria_id=1), headers=h_secretario)
    por_apellido = [s["apellido"] for s in client.get("/socios", headers=h_secretario).json()]
    por_categoria = [s["apellido"] for s in client.get("/socios", params={"orden": "categoria"},
                                                       headers=h_secretario).json()]
    assert por_apellido == ["Aguirre", "Zárate"]
    assert por_categoria == ["Zárate", "Aguirre"]  # Cat. 2014 antes que Cat. 2015
