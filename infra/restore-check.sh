#!/usr/bin/env bash
# Monthly restore test (NFR-08): restore a backup into a SCRATCH database and compare it with
# the live one. The live database and files are never touched.
#   infra/restore-check.sh /var/backups/novu/daily/novu-2026-12-11T0200.tar.gz
# Exit code 0 = the backup restores and looks complete. See docs/RUNBOOK.md.
#
# Production (default): runs psql/pg_restore inside the postgres container.
# Local test without Docker: set LOCAL_PG_BIN to a folder with psql and pg_restore, and
# PGHOST / PGPORT / PGUSER / PGPASSWORD / PGDATABASE for the live database.
set -euo pipefail

archive="${1:?usage: restore-check.sh <backup.tar.gz>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRATCH_DB="${SCRATCH_DB:-novu_restore_check}"
KEEP_SCRATCH="${KEEP_SCRATCH:-0}"

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] restore-check: $*"; }
fail() { log "FAILED: $*"; exit 1; }

if [[ -n "${LOCAL_PG_BIN:-}" ]]; then
  live_db="${PGDATABASE:?set PGDATABASE}"
  psql_live() { "$LOCAL_PG_BIN/psql" -X -q -At -v ON_ERROR_STOP=1 -d "$live_db" "$@"; }
  psql_scratch() { "$LOCAL_PG_BIN/psql" -X -q -At -v ON_ERROR_STOP=1 -d "$SCRATCH_DB" "$@"; }
  psql_admin() { "$LOCAL_PG_BIN/psql" -X -q -At -v ON_ERROR_STOP=1 -d postgres "$@"; }
  restore() { "$LOCAL_PG_BIN/pg_restore" --no-owner --no-privileges -d "$SCRATCH_DB" "$1"; }
else
  # Compose would look for .env next to the compose file; ours is in the repository root.
  ENV_FILE="${ENV_FILE:-$SCRIPT_DIR/../.env}"
  COMPOSE=(docker compose -f "${COMPOSE_FILE:-$SCRIPT_DIR/docker-compose.yml}")
  if [[ -f "$ENV_FILE" ]]; then COMPOSE+=(--env-file "$ENV_FILE"); fi
  pg() { "${COMPOSE[@]}" exec -T postgres sh -c "$1"; }
  live_db='$POSTGRES_DB'
  psql_live() { pg "psql -X -q -At -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" $*"; }
  psql_scratch() { pg "psql -X -q -At -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d $SCRATCH_DB $*"; }
  psql_admin() { pg "psql -X -q -At -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d postgres $*"; }
  restore() { pg "pg_restore --no-owner --no-privileges -U \"\$POSTGRES_USER\" -d $SCRATCH_DB" < "$1"; }
fi

[[ -f "$archive" ]] || fail "no such file: $archive"
work="$(mktemp -d)"
cleanup() {
  rm -rf "$work"
  if [[ "$KEEP_SCRATCH" != "1" ]]; then
    psql_admin -c "DROP DATABASE IF EXISTS $SCRATCH_DB" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

log "checking archive $archive"
tar -C "$work" -xzf "$archive" || fail "archive cannot be extracted"
[[ -s "$work/db.dump" ]] || fail "db.dump is missing or empty"
[[ -f "$work/files.tar" ]] || fail "files.tar is missing"
files_in_backup=$(tar -tf "$work/files.tar" | grep -cv '/$' || true)
log "files.tar holds $files_in_backup file(s)"

log "restoring into scratch database $SCRATCH_DB"
psql_admin -c "DROP DATABASE IF EXISTS $SCRATCH_DB" >/dev/null
psql_admin -c "CREATE DATABASE $SCRATCH_DB" >/dev/null
started=$(date +%s)
restore "$work/db.dump" || fail "pg_restore reported errors"
log "database restored in $(( $(date +%s) - started )) s"

version=$(psql_scratch -c "SELECT version_num FROM alembic_version" | tr -d '\r' || true)
live_version=$(psql_live -c "SELECT version_num FROM alembic_version" | tr -d '\r')
[[ -n "$version" ]] || fail "restored database has no alembic_version"
log "schema version: backup $version, live $live_version"

# One "table=rows" line per table; \gexec runs the generated count queries.
count_sql="SELECT format('SELECT %L || ''='' || count(*) FROM %I', table_name, table_name)
  FROM information_schema.tables
  WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name \\gexec"
restored_counts=$(printf '%s\n' "$count_sql" | psql_scratch | tr -d '\r' | tr '\n' ' ')
live_counts=$(printf '%s\n' "$count_sql" | psql_live | tr -d '\r' | tr '\n' ' ')
[[ -n "$restored_counts" ]] || fail "restored database has no tables"

tables=0; differ=0
for pair in $restored_counts; do
  tables=$((tables + 1))
  table="${pair%%=*}"; n="${pair#*=}"
  live_n=$(tr ' ' '\n' <<<"$live_counts" | grep -E "^${table}=" | cut -d= -f2 || true)
  if [[ "$n" != "$live_n" ]]; then
    differ=$((differ + 1))
    log "  $table: backup $n rows, live ${live_n:-missing} (changed since the backup?)"
  fi
done
for key in users tenders accounts contacts kb_items; do
  log "  $key: $(tr ' ' '\n' <<<"$restored_counts" | grep -E "^${key}=" | cut -d= -f2) rows"
done
[[ "$(tr ' ' '\n' <<<"$restored_counts" | grep -E '^users=' | cut -d= -f2)" -gt 0 ]] \
  || fail "no users in the backup: an empty database was backed up"

log "OK: $tables tables restored, $differ differ from live (expected when the system was used" \
    "after the backup), $files_in_backup files"
