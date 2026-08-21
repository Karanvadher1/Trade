#!/usr/bin/env bash
# Save project source as a named snapshot (S1, S2, S3, ...).
# Usage: ./scripts/save-snapshot.sh S1 ["optional note"]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="${1:-}"
NOTE="${2:-}"

if [[ -z "$NAME" ]]; then
  echo "Usage: $0 <S1|S2|S3|...> [note]"
  exit 1
fi

if [[ ! "$NAME" =~ ^S[0-9]+$ ]]; then
  echo "Snapshot name must look like S1, S2, S3 (got: $NAME)"
  exit 1
fi

SNAP_DIR="$ROOT/.snapshots"
ARCHIVE="$SNAP_DIR/${NAME}.tar.gz"
META="$SNAP_DIR/${NAME}.meta.json"

mkdir -p "$SNAP_DIR"

if [[ -f "$ARCHIVE" ]]; then
  echo "Overwriting existing snapshot: $NAME"
fi

cd "$ROOT"
tar -czf "$ARCHIVE" \
  --exclude='./.snapshots' \
  --exclude='./node_modules' \
  --exclude='./frontend/node_modules' \
  --exclude='./frontend/dist' \
  --exclude='./__pycache__' \
  --exclude='./*/__pycache__' \
  --exclude='./*/*/__pycache__' \
  --exclude='./.venv' \
  --exclude='./venv' \
  --exclude='./backend/.venv' \
  --exclude='./.pytest_cache' \
  --exclude='./backend/.pytest_cache' \
  --exclude='./postgres_data' \
  --exclude='./.env' \
  .

BYTES=$(stat -c%s "$ARCHIVE" 2>/dev/null || stat -f%z "$ARCHIVE")
CREATED=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

cat > "$META" <<EOF
{
  "name": "$NAME",
  "created_at": "$CREATED",
  "note": $(python3 -c "import json; print(json.dumps('''$NOTE'''))" 2>/dev/null || echo "\"$NOTE\""),
  "archive": "${NAME}.tar.gz",
  "size_bytes": $BYTES,
  "excludes_env": true
}
EOF

echo "Saved snapshot $NAME"
echo "  Archive: $ARCHIVE"
echo "  Size:    $(du -h "$ARCHIVE" | cut -f1)"
echo "  Meta:    $META"
echo ""
echo "Restore later: ./scripts/restore-snapshot.sh $NAME"
