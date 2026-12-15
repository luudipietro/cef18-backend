from datetime import date

from sqlalchemy import select

from app.dominio import Cargo, Persona, Socio
from tests.conftest import cobrar, datos_socio, pagar_seguro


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


def test_busqueda_devuelve_a_todos_y_revisa_la_deuda_de_todos(client, db, h_secretario, socio):
    """Con cientos de socios no se corta la lista, y «con deuda» encuentra al último por orden alfabético."""
    for i in range(210):
        p = Persona(dni=str(60000000 + i), nombre="Al", apellido=f"Abad{i:03d}")
        db.add(p)
        db.flush()
        db.add(Socio(id=p.id, numero_socio=1000 + i, fecha_ingreso=date.today(), categoria_id=1, arancel_id=1))
    db.commit()
    todos = client.get("/socios", headers=h_secretario).json()
    assert len(todos) == 211
    assert len(client.get("/socios", params={"limite": 8}, headers=h_secretario).json()) == 8
    deudores = client.get("/socios", params={"con_deuda": True}, headers=h_secretario).json()
    assert [s["id"] for s in deudores] == [socio["id"]]
    assert deudores[0]["deuda"] == 95000


def test_orden_alfabetico_sin_distinguir_tildes(client, h_secretario, socio):
    for dni, apellido in (("47000001", "Zárate"), ("47000002", "Álvarez"), ("47000003", "benítez")):
        client.post("/socios", json=datos_socio(dni=dni, apellido=apellido), headers=h_secretario)
    lista = client.get("/socios", headers=h_secretario).json()
    assert [s["apellido"] for s in lista] == ["Álvarez", "benítez", "Pérez", "Zárate"]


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


def _ingreso_hace_dos_meses() -> str:
    """Fecha de ingreso que deja al socio con 3 cuotas (los últimos tres meses), en cualquier mes del año."""
    hoy = date.today()
    anio, mes = (hoy.year, hoy.month - 2) if hoy.month > 2 else (hoy.year - 1, hoy.month + 10)
    return date(anio, mes, 1).isoformat()


def _cuotas(client, h, socio_id) -> list[dict]:
    e = client.get(f"/socios/{socio_id}/estado-cuenta", headers=h).json()
    return sorted((c for c in e["cargos"] if c["tipo"] == "CUOTA"), key=lambda c: (c["periodo"], c["id"]))


def _cambiar_arancel(client, h, datos, arancel_id):
    r = client.put(f"/socios/{datos['id']}", json={**datos, "arancel_id": arancel_id}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_cambio_de_arancel_regenera_las_cuotas_pendientes(client, h_secretario, db):
    datos = datos_socio(fecha_ingreso=_ingreso_hace_dos_meses())
    socio = client.post("/socios", json=datos, headers=h_secretario).json()
    ids_antes = {c["id"] for c in _cuotas(client, h_secretario, socio["id"])}

    _cambiar_arancel(client, h_secretario, {**datos, "id": socio["id"]}, 3)  # Completa → 2 Hermanos

    cuotas = _cuotas(client, h_secretario, socio["id"])
    anuladas = [c for c in cuotas if c["estado"] == "ANULADO"]
    nuevas = [c for c in cuotas if c["id"] not in ids_antes]
    assert len(anuladas) == 3 and len(nuevas) == 3
    assert {c["id"] for c in anuladas} == ids_antes
    assert all(c["motivo_anulacion"] == "Cambio de arancel" for c in anuladas)
    assert all(c["monto_total"] == 40000 and c["estado"] == "PENDIENTE" for c in nuevas)
    assert [c["periodo"] for c in nuevas] == [c["periodo"] for c in anuladas]
    ids = [c["id"] for c in nuevas]
    assert set(db.scalars(select(Cargo.arancel_id).where(Cargo.id.in_(ids)))) == {3}


def test_cambio_de_arancel_no_toca_cuotas_pagadas_ni_parciales(client, h_secretario):
    datos = datos_socio(fecha_ingreso=_ingreso_hace_dos_meses())
    socio = client.post("/socios", json=datos, headers=h_secretario).json()
    pagar_seguro(client, h_secretario, socio["id"])
    c1, c2, c3 = _cuotas(client, h_secretario, socio["id"])
    r = cobrar(client, h_secretario, socio["id"],
               [{"cargo_id": c1["id"]}, {"cargo_id": c2["id"], "monto_nominal": 20000}],
               [{"metodo_pago_id": 1, "monto": 65000}])
    assert r.status_code == 201, r.text

    _cambiar_arancel(client, h_secretario, {**datos, "id": socio["id"]}, 3)

    por_id = {c["id"]: c for c in _cuotas(client, h_secretario, socio["id"])}
    assert (por_id[c1["id"]]["estado"], por_id[c1["id"]]["monto_total"]) == ("PAGADO", 45000)
    assert (por_id[c2["id"]]["estado"], por_id[c2["id"]]["monto_total"]) == ("PARCIAL", 45000)
    assert por_id[c3["id"]]["estado"] == "ANULADO"
    nuevas = [c for i, c in por_id.items() if i not in (c1["id"], c2["id"], c3["id"])]
    assert [(c["periodo"], c["monto_total"]) for c in nuevas] == [(c3["periodo"], 40000)]


def test_cambio_a_beca_genera_cuotas_pagadas(client, h_secretario, socio):
    _cambiar_arancel(client, h_secretario, {**datos_socio(), "id": socio["id"]}, 2)  # Beca
    vieja, nueva = _cuotas(client, h_secretario, socio["id"])
    assert vieja["estado"] == "ANULADO"
    assert (nueva["estado"], nueva["monto_total"], nueva["arancel_id"]) == ("PAGADO", 0, 2)


def test_editar_sin_cambiar_arancel_no_anula_cuotas(client, h_secretario, socio):
    r = client.put(f"/socios/{socio['id']}", json=datos_socio(telefono="381 444"), headers=h_secretario)
    assert r.status_code == 200, r.text
    assert [c["estado"] for c in _cuotas(client, h_secretario, socio["id"])] == ["PENDIENTE"]


def test_las_cuotas_guardan_el_arancel_y_el_seguro_no(client, h_secretario, socio):
    e = client.get(f"/socios/{socio['id']}/estado-cuenta", headers=h_secretario).json()
    assert {c["tipo"]: c["arancel_id"] for c in e["cargos"]} == {"CUOTA": 1, "SEGURO": None}


def test_cuota_adelantada_guarda_el_arancel_del_socio(client, h_secretario):
    socio = client.post("/socios", json=datos_socio(arancel_id=3), headers=h_secretario).json()
    r = client.post("/cargos/cuota-adelantada", json={"socio_id": socio["id"], "periodo": "2027-01"},
                    headers=h_secretario)
    assert r.status_code == 200, r.text
    assert (r.json()["arancel_id"], r.json()["monto_total"]) == (3, 40000)


def _meses_atras(n: int, dia: int = 1) -> date:
    hoy = date.today()
    total = hoy.year * 12 + hoy.month - 1 - n
    return date(total // 12, total % 12 + 1, dia)


def _cambiar_ingreso(client, h, datos, socio_id, fecha: date):
    r = client.put(f"/socios/{socio_id}", json={**datos, "fecha_ingreso": fecha.isoformat()}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["fecha_ingreso"] == fecha.isoformat()


def test_ingreso_hacia_atras_genera_las_cuotas_que_faltaban(client, h_secretario):
    datos = datos_socio(fecha_ingreso=_meses_atras(1).isoformat())
    socio = client.post("/socios", json=datos, headers=h_secretario).json()
    antes = _cuotas(client, h_secretario, socio["id"])
    assert len(antes) == 2
    # Una cuota anulada a propósito no se repone
    client.post(f"/cargos/{antes[0]['id']}/anular", json={"motivo": "Lesión"}, headers=h_secretario)

    _cambiar_ingreso(client, h_secretario, datos, socio["id"], _meses_atras(3, 20))
    cuotas = _cuotas(client, h_secretario, socio["id"])
    periodos = [c["periodo"] for c in cuotas if c["estado"] != "ANULADO"]
    assert periodos == [f"{_meses_atras(n):%Y-%m}" for n in (3, 2, 0)]
    assert len(cuotas) == 4  # 2 nuevas + la anulada + la del mes actual


def test_ingreso_hacia_adelante_anula_las_pendientes_anteriores(client, h_secretario):
    datos = datos_socio(fecha_ingreso=_meses_atras(2).isoformat())
    socio = client.post("/socios", json=datos, headers=h_secretario).json()
    pagar_seguro(client, h_secretario, socio["id"])
    primera = _cuotas(client, h_secretario, socio["id"])[0]
    r = cobrar(client, h_secretario, socio["id"], [{"cargo_id": primera["id"]}], [{"metodo_pago_id": 1, "monto": 45000}])
    assert r.status_code == 201

    _cambiar_ingreso(client, h_secretario, datos, socio["id"], _meses_atras(0))
    cuotas = {c["periodo"]: c for c in _cuotas(client, h_secretario, socio["id"])}
    assert cuotas[f"{_meses_atras(2):%Y-%m}"]["estado"] == "PAGADO"       # con pagos: no se toca
    anulada = cuotas[f"{_meses_atras(1):%Y-%m}"]
    assert anulada["estado"] == "ANULADO" and "fecha de ingreso" in anulada["motivo_anulacion"]
    assert cuotas[f"{_meses_atras(0):%Y-%m}"]["estado"] == "PENDIENTE"
