#!/usr/bin/env bash
# Start backend (:8000) + frontend (:5173) together. Ctrl+C stops both.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

BACKEND_PID=""

cleanup() {
  if [[ -n "$BACKEND_PID" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo ""
    echo "Stopping backend (pid $BACKEND_PID)..."
    kill "$BACKEND_PID" 2>/dev/null || true
    wait "$BACKEND_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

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

python3 -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

echo ""
echo "Backend:  http://localhost:8000/docs  (pid $BACKEND_PID)"
echo "Frontend: http://localhost:5173"
echo "Press Ctrl+C to stop both."
echo ""

cd "$ROOT/frontend"
if [[ ! -d node_modules ]]; then
  npm install
fi
exec npm run dev
