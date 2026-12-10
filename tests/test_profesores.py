from datetime import date, timedelta


def datos_profesor(**extra):
    base = {"dni": "27.111.222", "nombre": "Raúl", "apellido": "Gómez", "telefono": "381 555-1111"}
    base.update(extra)
    return base


def alta(client, h, **extra):
    r = client.post("/profesores", json=datos_profesor(**extra), headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def asignar(client, h, profesor_id, categoria_id, fecha_desde=None):
    return client.post(f"/profesores/{profesor_id}/categorias",
                       json={"categoria_id": categoria_id, "fecha_desde": fecha_desde}, headers=h)


def test_alta_de_profesor_normaliza_el_dni(client, h_admin):
    p = alta(client, h_admin)
    assert (p["dni"], p["apellido"], p["asignaciones"]) == ("27111222", "Gómez", [])
    assert client.post("/profesores", json=datos_profesor(), headers=h_admin).status_code == 409


def test_un_socio_tambien_puede_ser_profesor(client, h_admin, socio):
    p = alta(client, h_admin, dni=socio["dni"], nombre="Otro", apellido="Nombre")
    assert p["id"] == socio["id"]
    assert (p["nombre"], p["apellido"]) == (socio["nombre"], socio["apellido"])  # no pisa los datos de la persona


def test_varios_profesores_en_una_categoria(client, h_admin):
    a = alta(client, h_admin)
    b = alta(client, h_admin, dni="28222333", nombre="Laura", apellido="Ruiz")
    assert asignar(client, h_admin, a["id"], 1).status_code == 200
    r = asignar(client, h_admin, b["id"], 1)
    assert r.status_code == 200, r.text
    assert r.json()["categorias_vigentes"] == ["Cat. 2014"]
    nombres = [p["apellido"] for p in client.get("/profesores", headers=h_admin).json()
               if "Cat. 2014" in p["categorias_vigentes"]]
    assert nombres == ["Gómez", "Ruiz"]


def test_no_se_superpone_la_misma_categoria(client, h_admin):
    p = alta(client, h_admin)
    assert asignar(client, h_admin, p["id"], 1).status_code == 200
    r = asignar(client, h_admin, p["id"], 1)
    assert r.status_code == 409 and "ya está asignado" in r.json()["detail"]
    assert asignar(client, h_admin, p["id"], 2).status_code == 200  # otra categoría, sí


def test_cerrar_asignacion_no_la_borra(client, h_admin):
    p = alta(client, h_admin)
    hace_un_mes = (date.today() - timedelta(days=30)).isoformat()
    asig = asignar(client, h_admin, p["id"], 1, hace_un_mes).json()["asignaciones"][0]
    ayer = (date.today() - timedelta(days=1)).isoformat()
    r = client.post(f"/profesores/{p['id']}/categorias/{asig['id']}/cerrar", json={"fecha_hasta": ayer},
                    headers=h_admin)
    assert r.status_code == 200, r.text
    cerrada = r.json()["asignaciones"][0]
    assert (cerrada["fecha_hasta"], cerrada["vigente"]) == (ayer, False)
    assert r.json()["categorias_vigentes"] == []
    # cerrada, se puede volver a asignar desde hoy
    assert asignar(client, h_admin, p["id"], 1).status_code == 200
    otra_vez = client.post(f"/profesores/{p['id']}/categorias/{asig['id']}/cerrar", json={}, headers=h_admin)
    assert otra_vez.status_code == 409


def test_modificar_profesor(client, h_admin):
    p = alta(client, h_admin)
    r = client.put(f"/profesores/{p['id']}", json=datos_profesor(telefono="381 999", email="r@cef18.local"),
                   headers=h_admin)
    assert r.status_code == 200, r.text
    assert (r.json()["telefono"], r.json()["email"]) == ("381 999", "r@cef18.local")


def test_permisos_de_profesores(client, h_admin, h_secretario, h_pagos):
    alta(client, h_admin)
    assert client.get("/profesores", headers=h_pagos).status_code == 200      # el encargado consulta
    assert client.get("/profesores", headers=h_secretario).status_code == 403
    assert client.post("/profesores", json=datos_profesor(dni="30111222"), headers=h_pagos).status_code == 403
