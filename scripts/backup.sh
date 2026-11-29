#!/usr/bin/env bash
# LactoCore backup: PostgreSQL dump + uploaded workbooks + ML artifacts (model registry files).
# Usage: scripts/backup.sh [target-dir]      (run from the repository root, stack started with docker compose)
set -euo pipefail
OUT="${1:-./backups}/lactocore-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
PROJECT="$(docker compose ps --format '{{.Project}}' | head -1)"
echo "→ database dump"
docker compose exec -T db pg_dump -U boviid -d boviid --format=custom --no-owner > "$OUT/db.dump"
echo "→ uploaded workbooks and ML artifacts"
for vol in imports ml; do
  docker run --rm -v "${PROJECT}_${vol}:/src:ro" -v "$(cd "$OUT" && pwd):/dst" alpine tar czf "/dst/${vol}.tar.gz" -C /src .
done
( cd "$OUT" && sha256sum db.dump imports.tar.gz ml.tar.gz > SHA256SUMS )
echo "backup written to $OUT"
echo "verify it with: scripts/verify_backup.sh $OUT"
