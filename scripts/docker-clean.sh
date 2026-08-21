#!/usr/bin/env bash
# Remove unused Docker images/containers for this project (keeps running postgres + backend).
set -euo pipefail

cd "$(dirname "$0")/.."

echo "Stopping and removing orphan containers..."
docker compose down --remove-orphans 2>/dev/null || true

echo "Removing dangling images from rebuilds..."
docker image prune -f

echo "Removing unused build cache..."
docker builder prune -f

# Old stack had redis — safe to drop if nothing else uses it
if docker image inspect redis:7-alpine >/dev/null 2>&1; then
  if ! docker ps -a --format '{{.Image}}' | grep -q 'redis'; then
    echo "Removing unused redis:7-alpine image..."
    docker rmi redis:7-alpine 2>/dev/null || true
  fi
fi

echo ""
echo "Remaining images:"
docker images

echo ""
echo "To start again: docker compose up -d"
