#!/usr/bin/env bash
# Restore a backup into the LIVE stack. Destructive for current data — asks for confirmation.
set -euo pipefail
# database role and name are read from the running db container (POSTGRES_USER / POSTGRES_DB in docker-compose.yml)
DB_USER="$(docker compose exec -T db printenv POSTGRES_USER | tr -d '\r')"
DB_NAME="$(docker compose exec -T db printenv POSTGRES_DB | tr -d '\r')"
DIR="${1:?usage: scripts/restore.sh <backup-dir>}"
( cd "$DIR" && sha256sum -c SHA256SUMS )
read -r -p "This REPLACES the current LactoCore database and files with $DIR. Type RESTORE to continue: " ok
[ "$ok" = "RESTORE" ] || { echo "aborted"; exit 1; }
PROJECT="$(docker compose ps --format '{{.Project}}' | head -1)"
docker compose stop backend frontend
docker compose exec -T db pg_restore -U "$DB_USER" -d "$DB_NAME" --clean --if-exists --no-owner < "$DIR/db.dump"
for vol in imports ml; do
  docker run --rm -v "${PROJECT}_${vol}:/dst" -v "$(cd "$DIR" && pwd):/src:ro" alpine sh -c "rm -rf /dst/* && tar xzf /src/${vol}.tar.gz -C /dst"
done
docker compose start backend frontend
echo "restored from $DIR"
