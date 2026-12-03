from datetime import date

from tests.conftest import datos_socio


def test_alta_genera_matricula_seguro_y_cuota_del_mes(client, h_secretario, socio):
    e = client.get(f"/socios/{socio['id']}/estado-cuenta", headers=h_secretario).json()
    tipos = sorted(c["tipo"] for c in e["pendientes"])
    assert tipos == ["CUOTA", "MATRICULA", "SEGURO"]
    cuota = next(c for c in e["pendientes"] if c["tipo"] == "CUOTA")
    assert cuota["monto_total"] == 45000  # monto del arancel "Completa"
    assert cuota["periodo"] == f"{date.today():%Y-%m}"
    assert e["deuda"] == 45000 + 50000 + 10000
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
    assert por_dni[0]["deuda"] == 105000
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
    assert len(e["cargos"]) == 3
