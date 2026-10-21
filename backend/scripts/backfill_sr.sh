#!/usr/bin/env bash
# Backfill versioned Support/Resistance levels using the project venv.
set -euo pipefail
BACKEND_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$BACKEND_ROOT"

if [[ ! -x .venv/bin/python ]]; then
  echo "Creating backend/.venv and installing deps..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -e ".[dev]"
fi

exec .venv/bin/python -m scripts.backfill_support_resistance "$@"
