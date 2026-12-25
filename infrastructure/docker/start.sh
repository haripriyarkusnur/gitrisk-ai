#!/bin/sh
# Single-server start: update the database, then serve.
set -e
alembic upgrade head
exec uvicorn backend.app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
