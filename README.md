# cef18-backend

API del Sistema de Gestión de Cobros, Pago a Profesores y Caja Diaria del **Club Educador de Fútbol 18**.
Contiene las capas **Modelo** y **Controlador** del patrón MVC. La **Vista** está en el repositorio
`cef18-frontend`.

## Estructura (MVC)

```
app/
  models/        Modelo: entidades SQLAlchemy (Persona, Socio, Cargo, Cobro, CobroCargo, ...)
  services/      Modelo: reglas de negocio (alta con cargos, cuotas mensuales, cobros, descuentos)
  controllers/   Controlador: routers FastAPI (validan, autorizan por rol y delegan en services)
  schemas/       Contratos de entrada/salida (Pydantic)
  core/          Configuración, base de datos, seguridad (JWT + hash de contraseñas)
  seed.py        Datos de desarrollo (catálogos, usuarios de prueba y socios ficticios)
alembic/         Migraciones del esquema
tests/           Pruebas automatizadas (pytest) sobre una base PostgreSQL separada
```

## Puesta en marcha (desarrollo)

Requisitos: Python 3.12+ y Docker.

```powershell
docker compose up -d                    # PostgreSQL 16 en el puerto 5433 (+ base cef18_test)
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env                  # ajustar si hace falta
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m app.seed        # datos ficticios de desarrollo
.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

Documentación interactiva de la API: http://localhost:8000/docs

Los usuarios de prueba (`admin`, `secretario`, `pagos`) y sus contraseñas están en `.env.example`
(solo para desarrollo).

## Pruebas

```powershell
.venv\Scripts\python -m pytest
```

## Reglas de negocio implementadas

- Alta de socio → cargos de matrícula, seguro (pago único o en cuotas) y cuota del mes de ingreso.
- Cuota mensual según el arancel del socio (montos fijos); generación mensual por botón de administración
  y cuotas adelantadas, sin duplicar períodos. Beca (monto 0) → cuota sin deuda.
- Un cobro puede cancelar varios cargos, total o parcialmente, y dividirse entre métodos de pago
  (la suma debe coincidir con el total).
- Descuentos por línea, con motivo y autorización de un administrador. `monto_cobrado` (nominal menos
  descuento) es la base para la liquidación a profesores.
- Anulación de cargos pendientes con motivo, fecha y responsable (nunca se borran).
- Regla «no se cobra la cuota sin el seguro pagado»: configurable con `SEGURO_ANTES_QUE_CUOTA`
  (desactivada hasta que el club la confirme).
- Roles: secretario (cobra y da altas), encargado de pagos (consulta, sin cobrar) y administrador.
