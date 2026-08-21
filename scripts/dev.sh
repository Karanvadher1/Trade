#!/usr/bin/env bash
# Local dev: Postgres in Docker, FastAPI on host (instant --reload, no image rebuilds).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if docker compose ps --status running backend 2>/dev/null | grep -q backend; then
  echo "Stopping Docker backend (port 8000) — using local uvicorn instead."
  docker compose --profile docker-backend stop backend 2>/dev/null || docker compose stop backend 2>/dev/null || true
fi

if docker compose up -d postgres 2>/dev/null; then
  echo "Waiting for Docker Postgres..."
  for _ in $(seq 1 30); do
    if docker compose exec -T postgres pg_isready -U trade_user -d trade_db >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
else
  echo "Docker Postgres not started (port 5432 may be in use)."
  echo "Using DATABASE_URL from .env — ensure Postgres is reachable."
fi

cd "$ROOT/backend"

if ! python3 -c "import app" 2>/dev/null; then
  echo "Installing backend dependencies (one-time)..."
  python3 -m pip install -e ".[dev]"
fi

export DATABASE_URL="${DATABASE_URL:-postgresql+asyncpg://trade_user:trade_pass@localhost:5432/trade_db}"
echo "DATABASE_URL=$DATABASE_URL"

alembic upgrade head

echo ""
echo "API: http://localhost:8000/docs"
echo "Run frontend in another terminal: cd frontend && npm run dev"
echo ""

exec python3 -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
