# cef18-backend

API del Sistema de Gestión de Cobros, Pago a Profesores y Caja Diaria del **Club Educador de Fútbol 18**.
En el patrón MVC del sistema corresponde al **Modelo** y al **Controlador**. La **Vista** está en el
repositorio `cef18-frontend`.

## Estructura en capas

```
app/
  api/              Capa API (Controlador): FastAPI, controladores por recurso, esquemas de respuesta,
    controladores/  autenticación y permisos por rol
    esquemas/
    dependencias.py
    main.py
  aplicacion/       Capa de Aplicación: casos de uso (alta de socios, cuotas, cobros, anulaciones)
    dto.py          datos de entrada de los casos de uso
  dominio/          Capa de Dominio: entidades (Persona, Socio, Cargo, Cobro, ...), estados y errores
  infraestructura/  Capa de Infraestructura: configuración, base de datos, seguridad (JWT, hash) y seed
alembic/            Migraciones del esquema
tests/              Pruebas automatizadas (pytest) sobre una base PostgreSQL separada
```

Las dependencias van en un solo sentido: `api → aplicacion → dominio`. `infraestructura` provee la
conexión, la configuración y la seguridad.

## Puesta en marcha (desarrollo)

Requisitos: [uv](https://docs.astral.sh/uv/) y Docker.

```powershell
docker compose up -d                                  # PostgreSQL 16 en el puerto 5433 (+ base cef18_test)
uv sync                                               # crea .venv e instala dependencias
copy .env.example .env
uv run alembic upgrade head
uv run python -m app.infraestructura.seed             # datos ficticios de desarrollo
uv run uvicorn app.api.main:app --reload --port 8000
```

Documentación interactiva de la API: http://localhost:8000/docs

Los usuarios de prueba (`admin`, `secretario`, `pagos`) y sus contraseñas están en `.env.example`
(solo para desarrollo).

## Producción

La imagen Docker (`Dockerfile`) aplica las migraciones, ejecuta `python -m app.infraestructura.inicializar`
(catálogos del club y primer administrador desde variables de entorno, sin datos de prueba) y levanta uvicorn.
El despliegue completo está en el repositorio `cef18-deploy`.

## Pruebas

```powershell
uv run pytest
```

## Reglas de negocio implementadas

- Alcance de cobro: **cuotas sociales y seguros**.
- Alta de socio → cargos del seguro (pago único o en cuotas) y de la cuota del mes de ingreso.
- Cuota mensual según el arancel del socio (montos fijos); generación mensual por botón de administración
  y cuotas adelantadas, sin duplicar períodos. Beca (monto 0) → cuota sin deuda.
- No se cobra la cuota social sin el seguro pagado; si el seguro va en cuotas, basta la primera
  (configurable con `SEGURO_ANTES_QUE_CUOTA`).
- Un cobro puede cancelar varios cargos, total o parcialmente, y dividirse entre métodos de pago
  (la suma debe coincidir con el total).
- Descuentos por línea, con motivo y autorización de un administrador. `monto_cobrado` (nominal menos
  descuento) es la base para la liquidación a profesores.
- Anulación de cargos pendientes (secretario o administrador) con motivo, fecha y responsable; nunca se
  borran.
- Alta con ingreso en un mes anterior → cuotas desde ese mes hasta el actual. Una cuota anulada puede volver a
  generarse.
- Anulación de cobros registrados por error (con motivo): los cargos vuelven a quedar pendientes.
- Cambio de modalidad del seguro (único / cuotas) mientras no tenga pagos.
- Gestión de usuarios (solo administrador): alta, edición de datos y rol, activar / desactivar y restablecer
  contraseña. No se puede desactivar ni quitar el rol al último administrador activo, ni a uno mismo.
- Roles: secretario (cobra, da altas y anula), encargado de pagos (consulta, sin cobrar) y administrador.
