#!/bin/sh
# Arranque del contenedor: migraciones, datos iniciales (idempotente) y servidor.
set -e
alembic upgrade head
python -m app.infraestructura.inicializar
exec uvicorn app.api.main:app --host 0.0.0.0 --port 8000 --workers "${UVICORN_WORKERS:-2}" \
  --proxy-headers --forwarded-allow-ips="*" --root-path "${ROOT_PATH:-}"
