#!/usr/bin/env bash
# List saved snapshots (S1, S2, S3, ...).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SNAP_DIR="$ROOT/.snapshots"

if [[ ! -d "$SNAP_DIR" ]] || ! ls "$SNAP_DIR"/*.tar.gz &>/dev/null; then
  echo "No snapshots saved yet."
  echo "Save one: ./scripts/save-snapshot.sh S1"
  exit 0
fi

for archive in "$SNAP_DIR"/*.tar.gz; do
  name=$(basename "$archive" .tar.gz)
  size=$(du -h "$archive" | cut -f1)
  meta="$SNAP_DIR/${name}.meta.json"
  if [[ -f "$meta" ]]; then
    created=$(python3 -c "import json; print(json.load(open('$meta')).get('created_at','?'))" 2>/dev/null || echo "?")
    note=$(python3 -c "import json; n=json.load(open('$meta')).get('note',''); print(n if n else '-')" 2>/dev/null || echo "-")
    echo "$name  $size  $created  $note"
  else
    echo "$name  $size"
  fi
done
