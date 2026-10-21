#!/usr/bin/env bash
# Run alembic with the project venv (SQLAlchemy 2.x). Do NOT use system alembic.
set -euo pipefail
# This script lives in backend/scripts/ — project root is the parent directory.
BACKEND_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$BACKEND_ROOT"

if [[ ! -x .venv/bin/alembic ]]; then
  echo "Creating backend/.venv and installing deps..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -e ".[dev]"
fi

.venv/bin/python -c "import sqlalchemy; from sqlalchemy.orm import DeclarativeBase; print('SQLAlchemy', sqlalchemy.__version__)"
exec .venv/bin/alembic "$@"
