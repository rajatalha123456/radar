#!/usr/bin/env bash
# Nightly backup (NFR-08): pg_dump + file volume -> one archive. Keeps 14 daily, 8 weekly.
# Install with cron at 02:00 PKT (see docs/RUNBOOK.md). BACKUP_DIR should be on a second disk.
#
# Overridable for testing or custom setups:
#   BACKUP_DIR     where archives go             (default /var/backups/novu)
#   COMPOSE_FILE   docker compose file           (default: infra/docker-compose.yml)
#   PG_DUMP_CMD    command writing a dump to stdout
#   FILES_TAR_SRC  local directory to archive instead of the backend's /data/files volume
#   FORCE_WEEKLY   1 = also store a weekly copy today (default: only on Sundays)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/novu}"
COMPOSE_FILE="${COMPOSE_FILE:-$SCRIPT_DIR/docker-compose.yml}"
KEEP_DAILY="${KEEP_DAILY:-14}"
KEEP_WEEKLY="${KEEP_WEEKLY:-8}"
# Compose would look for .env next to the compose file (infra/); ours is in the repository root.
ENV_FILE="${ENV_FILE:-$SCRIPT_DIR/../.env}"
COMPOSE=(docker compose -f "$COMPOSE_FILE")
if [[ -f "$ENV_FILE" ]]; then COMPOSE+=(--env-file "$ENV_FILE"); fi
PG_DUMP_CMD="${PG_DUMP_CMD:-}"

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] backup: $*"; }

mkdir -p "$BACKUP_DIR/daily" "$BACKUP_DIR/weekly"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

stamp="$(date +%Y-%m-%dT%H%M)"
archive="$BACKUP_DIR/daily/novu-$stamp.tar.gz"

log "dumping database"
if [[ -n "$PG_DUMP_CMD" ]]; then
  bash -c "$PG_DUMP_CMD" > "$work/db.dump"
else
  # Custom format (-Fc) so pg_restore can restore selectively and in parallel.
  "${COMPOSE[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
    > "$work/db.dump"
fi
[[ -s "$work/db.dump" ]] || { log "ERROR: empty database dump"; exit 1; }

log "archiving files volume"
if [[ -n "${FILES_TAR_SRC:-}" ]]; then
  tar -C "$FILES_TAR_SRC" -cf "$work/files.tar" --exclude=./backups .
else
  "${COMPOSE[@]}" exec -T backend tar -C /data/files -cf - . > "$work/files.tar"
fi

tar -C "$work" -czf "$archive.partial" db.dump files.tar
mv "$archive.partial" "$archive"
tar -tzf "$archive" > /dev/null  # verify the archive is readable
log "wrote $archive ($(du -h "$archive" | cut -f1))"

if [[ "${FORCE_WEEKLY:-0}" == "1" || "$(date +%u)" == "7" ]]; then
  weekly="$BACKUP_DIR/weekly/novu-$(date +%G-W%V).tar.gz"
  cp "$archive" "$weekly"
  log "weekly copy $weekly"
fi

rotate() {  # keep the newest N files matching novu-*.tar.gz in a directory
  local dir="$1" keep="$2"
  local files
  mapfile -t files < <(ls -1 "$dir"/novu-*.tar.gz 2>/dev/null | sort)
  local excess=$(( ${#files[@]} - keep ))
  if (( excess > 0 )); then
    for f in "${files[@]:0:excess}"; do rm -f -- "$f"; log "removed old $f"; done
  fi
}
rotate "$BACKUP_DIR/daily" "$KEEP_DAILY"
rotate "$BACKUP_DIR/weekly" "$KEEP_WEEKLY"
log "done"
