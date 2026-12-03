from tests.conftest import PASSWORD

NUEVO = {"dni": "33.444.555", "nombre": "Carla", "apellido": "Romero", "username": "CRomero",
         "password": "segura123", "rol": "SECRETARIO"}


def login(client, username, password):
    return client.post("/auth/login", json={"username": username, "password": password})


def test_solo_el_administrador_gestiona_usuarios(client, h_secretario, h_pagos):
    assert client.get("/usuarios", headers=h_secretario).status_code == 403
    assert client.post("/usuarios", json=NUEVO, headers=h_pagos).status_code == 403


def test_listar_usuarios(client, h_admin):
    r = client.get("/usuarios", headers=h_admin)
    assert r.status_code == 200
    assert {u["username"] for u in r.json()} == {"admin", "secretario", "pagos"}


def test_crear_usuario_y_que_pueda_ingresar(client, h_admin):
    r = client.post("/usuarios", json=NUEVO, headers=h_admin)
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["username"] == "cromero" and u["dni"] == "33444555" and u["activo"] and not u["es_socio"]
    assert login(client, "cromero", "segura123").status_code == 200


def test_usuario_repetido_y_contrasena_corta(client, h_admin):
    client.post("/usuarios", json=NUEVO, headers=h_admin)
    assert client.post("/usuarios", json={**NUEVO, "dni": "30111222"}, headers=h_admin).status_code == 409
    assert client.post("/usuarios", json={**NUEVO, "username": "otro"}, headers=h_admin).status_code == 409  # mismo DNI
    corta = client.post("/usuarios", json={**NUEVO, "username": "x2", "dni": "30111223", "password": "123"},
                        headers=h_admin)
    assert corta.status_code == 422


def test_un_socio_puede_ser_usuario(client, h_admin, socio):
    r = client.post("/usuarios", json={**NUEVO, "dni": socio["dni"], "username": "socio.usuario"}, headers=h_admin)
    assert r.status_code == 201, r.text
    assert r.json()["es_socio"] and r.json()["apellido"] == socio["apellido"]


def test_desactivar_impide_ingresar_y_reactivar(client, h_admin):
    uid = client.post("/usuarios", json=NUEVO, headers=h_admin).json()["id"]
    token = login(client, "cromero", "segura123").json()["access_token"]
    assert client.post(f"/usuarios/{uid}/desactivar", headers=h_admin).json()["activo"] is False
    assert login(client, "cromero", "segura123").status_code == 401
    assert client.get("/socios", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.post(f"/usuarios/{uid}/activar", headers=h_admin).json()["activo"] is True
    assert login(client, "cromero", "segura123").status_code == 200


def test_cambiar_rol_y_datos(client, h_admin):
    uid = client.post("/usuarios", json=NUEVO, headers=h_admin).json()["id"]
    r = client.put(f"/usuarios/{uid}", json={"nombre": "Carla Inés", "apellido": "Romero", "rol": "ENCARGADO_PAGOS"},
                   headers=h_admin)
    assert r.json()["rol"] == "ENCARGADO_PAGOS" and r.json()["nombre"] == "Carla Inés"


def test_restablecer_contrasena(client, h_admin):
    uid = client.post("/usuarios", json=NUEVO, headers=h_admin).json()["id"]
    assert client.post(f"/usuarios/{uid}/password", json={"password": "nueva-clave-1"}, headers=h_admin).status_code == 204
    assert login(client, "cromero", "segura123").status_code == 401
    assert login(client, "cromero", "nueva-clave-1").status_code == 200


def test_el_admin_no_se_desactiva_ni_cambia_su_rol(client, h_admin):
    yo = next(u for u in client.get("/usuarios", headers=h_admin).json() if u["username"] == "admin")
    assert client.post(f"/usuarios/{yo['id']}/desactivar", headers=h_admin).status_code == 409
    r = client.put(f"/usuarios/{yo['id']}", json={"nombre": "Admin", "apellido": "Prueba", "rol": "SECRETARIO"},
                   headers=h_admin)
    assert r.status_code == 409


def test_siempre_queda_un_administrador_activo(client, h_admin):
    otro = client.post("/usuarios", json={**NUEVO, "rol": "ADMIN"}, headers=h_admin).json()
    h_otro = {"Authorization": f"Bearer {login(client, 'cromero', 'segura123').json()['access_token']}"}
    yo = next(u for u in client.get("/usuarios", headers=h_admin).json() if u["username"] == "admin")
    # con dos administradores, el otro puede desactivar a «admin»…
    assert client.post(f"/usuarios/{yo['id']}/desactivar", headers=h_otro).status_code == 200
    # …pero ahora es el único activo: no puede quitarse el rol ni nadie desactivarlo
    r = client.put(f"/usuarios/{otro['id']}", json={"nombre": "Carla", "apellido": "Romero", "rol": "SECRETARIO"},
                   headers=h_otro)
    assert r.status_code == 409
    assert login(client, "admin", PASSWORD).status_code == 401
