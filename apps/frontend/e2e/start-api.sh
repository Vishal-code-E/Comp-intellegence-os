#!/usr/bin/env bash
# Starts the API for end-to-end tests on a fresh *_e2e database.
set -euo pipefail
cd "$(dirname "$0")/../../backend"
PY="${E2E_PYTHON:-../../.venv/bin/python}"
"$PY" scripts/dev_support.py create-db
"$PY" -m alembic downgrade base >/dev/null
"$PY" -m alembic upgrade head >/dev/null
exec "$PY" -m uvicorn comi_api.main:app --host 127.0.0.1 --port "${E2E_API_PORT:-8011}"
