#!/usr/bin/env bash
# Restore project source from a named snapshot (S1, S2, S3, ...).
# Usage: ./scripts/restore-snapshot.sh S1

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="${1:-}"

if [[ -z "$NAME" ]]; then
  echo "Available snapshots:"
  ls -1 "$ROOT/.snapshots"/*.tar.gz 2>/dev/null | xargs -I{} basename {} .tar.gz || echo "  (none)"
  echo ""
  echo "Usage: $0 <S1|S2|S3|...>"
  exit 1
fi

if [[ ! "$NAME" =~ ^S[0-9]+$ ]]; then
  echo "Snapshot name must look like S1, S2, S3 (got: $NAME)"
  exit 1
fi

ARCHIVE="$ROOT/.snapshots/${NAME}.tar.gz"
META="$ROOT/.snapshots/${NAME}.meta.json"

if [[ ! -f "$ARCHIVE" ]]; then
  echo "Snapshot not found: $ARCHIVE"
  exit 1
fi

if [[ -f "$META" ]]; then
  echo "Snapshot metadata:"
  cat "$META"
  echo ""
fi

echo "WARNING: This will overwrite project files (except .snapshots, .env, node_modules)."
echo "Archive: $ARCHIVE"
read -r -p "Type $NAME to confirm restore: " CONFIRM

if [[ "$CONFIRM" != "$NAME" ]]; then
  echo "Aborted."
  exit 1
fi

cd "$ROOT"
tar -xzf "$ARCHIVE"

echo "Restored snapshot $NAME"
echo "Re-run installs if needed:"
echo "  cd backend && pip install -e ."
echo "  cd frontend && npm install"
