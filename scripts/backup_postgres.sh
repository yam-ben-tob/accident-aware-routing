#!/bin/sh
# Runs as the db-backup service's entrypoint (see compose.real.yaml). Connection
# details come from the standard libpq PG* env vars, which pg_dump picks up
# automatically. Writes into a volume separate from postgres_data so deleting or
# corrupting the live database volume doesn't also destroy its own backups.
set -eu

interval="${BACKUP_INTERVAL_SECONDS:-86400}"
retention_days="${BACKUP_RETENTION_DAYS:-14}"
backup_dir="/backups"

mkdir -p "$backup_dir"

while true; do
  timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
  dest="$backup_dir/${PGDATABASE}_${timestamp}.sql.gz"
  tmp="${dest}.tmp"
  echo "[backup] starting dump to $dest"
  if pg_dump --no-owner --format=plain | gzip > "$tmp"; then
    mv "$tmp" "$dest"
    echo "[backup] wrote $dest"
  else
    echo "[backup] pg_dump failed, discarding partial file" >&2
    rm -f "$tmp"
  fi
  find "$backup_dir" -name "${PGDATABASE}_*.sql.gz" -mtime "+${retention_days}" -delete
  sleep "$interval"
done
