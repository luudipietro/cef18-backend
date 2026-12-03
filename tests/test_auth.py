from tests.conftest import PASSWORD, datos_socio


def test_login_correcto_devuelve_token_y_rol(client):
    r = client.post("/auth/login", json={"username": "secretario", "password": PASSWORD})
    assert r.status_code == 200
    assert r.json()["usuario"]["rol"] == "SECRETARIO"


def test_login_incorrecto_no_revela_cual_dato_falla(client):
    r1 = client.post("/auth/login", json={"username": "secretario", "password": "mal"})
    r2 = client.post("/auth/login", json={"username": "noexiste", "password": "mal"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json()


def test_sin_token_no_accede(client):
    assert client.get("/socios").status_code == 401


def test_token_invalido_no_accede(client):
    assert client.get("/socios", headers={"Authorization": "Bearer basura"}).status_code == 401


def test_encargado_de_pagos_no_puede_dar_altas_ni_cobrar(client, h_pagos):
    assert client.post("/socios", json=datos_socio(), headers=h_pagos).status_code == 403
    r = client.post("/cobros", json={"socio_id": 1, "lineas": [{"cargo_id": 1}],
                                     "pagos": [{"metodo_pago_id": 1, "monto": 1}]}, headers=h_pagos)
    assert r.status_code == 403


def test_encargado_de_pagos_puede_consultar(client, h_pagos, socio):
    assert client.get(f"/socios/{socio['id']}/estado-cuenta", headers=h_pagos).status_code == 200


def test_secretario_no_puede_generar_cuotas_mensuales(client, h_secretario, socio):
    assert client.post("/cargos/generar-mensual", json={"periodo": "2026-12"},
                       headers=h_secretario).status_code == 403


def test_encargado_de_pagos_no_puede_anular(client, h_pagos, socio):
    assert client.post("/cargos/1/anular", json={"motivo": "lesión"}, headers=h_pagos).status_code == 403
