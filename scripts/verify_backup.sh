#!/usr/bin/env bash
# Restores a backup into a TEMPORARY database inside the running db container and compares row counts
# with the live database. Nothing in the live database is changed. A backup is only trusted after this passes.
set -euo pipefail
# database role and name are read from the running db container (POSTGRES_USER / POSTGRES_DB in docker-compose.yml)
DB_USER="$(docker compose exec -T db printenv POSTGRES_USER | tr -d '\r')"
DB_NAME="$(docker compose exec -T db printenv POSTGRES_DB | tr -d '\r')"
DIR="${1:?usage: scripts/verify_backup.sh <backup-dir>}"
( cd "$DIR" && sha256sum -c SHA256SUMS )
TMP="lactocore_restore_check"
docker compose exec -T db psql -U "$DB_USER" -d postgres -qc "DROP DATABASE IF EXISTS $TMP" -c "CREATE DATABASE $TMP"
docker compose exec -T db pg_restore -U "$DB_USER" -d "$TMP" --no-owner < "$DIR/db.dump"
Q="select 'animals',count(*) from animals union all select 'milk_measurements',count(*) from milk_measurements union all
   select 'veterinary_records',count(*) from veterinary_records union all select 'milk_restrictions',count(*) from milk_restrictions union all
   select 'ml_models',count(*) from ml_models union all select 'audit_logs',count(*) from audit_logs order by 1"
LIVE=$(docker compose exec -T db psql -U "$DB_USER" -d "$DB_NAME" -At -c "$Q")
REST=$(docker compose exec -T db psql -U "$DB_USER" -d "$TMP" -At -c "$Q")
docker compose exec -T db psql -U "$DB_USER" -d postgres -qc "DROP DATABASE $TMP"
echo "live:     $(echo $LIVE)"
echo "restored: $(echo $REST)"
tar tzf "$DIR/ml.tar.gz" >/dev/null && tar tzf "$DIR/imports.tar.gz" >/dev/null
if [ "$LIVE" = "$REST" ]; then echo "OK: restore verified (row counts match; archives readable)"; else
  echo "NOTE: counts differ — expected only if data changed after the backup was taken"; exit 2; fi
