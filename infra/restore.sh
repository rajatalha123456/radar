#!/usr/bin/env bash
# Restore a backup made by backup.sh (NFR-08). See docs/RUNBOOK.md before running.
#   infra/restore.sh /var/backups/novu/daily/novu-2026-12-11T0200.tar.gz
# Stops the app containers, restores the database and the file volume, then starts them again.
set -euo pipefail

archive="${1:?usage: restore.sh <backup.tar.gz>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Compose would look for .env next to the compose file (infra/); ours is in the repository root.
ENV_FILE="${ENV_FILE:-$SCRIPT_DIR/../.env}"
COMPOSE=(docker compose -f "${COMPOSE_FILE:-$SCRIPT_DIR/docker-compose.yml}")
if [[ -f "$ENV_FILE" ]]; then COMPOSE+=(--env-file "$ENV_FILE"); fi
APP_SERVICES=(caddy frontend backend worker-default worker-ai beat)

[[ -f "$archive" ]] || { echo "No such file: $archive" >&2; exit 1; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xzf "$archive"
[[ -s "$work/db.dump" && -f "$work/files.tar" ]] || { echo "Archive is incomplete" >&2; exit 1; }

if [[ "${ASSUME_YES:-0}" != "1" ]]; then
  read -r -p "This REPLACES the current database and files with $archive. Type RESTORE: " answer
  [[ "$answer" == "RESTORE" ]] || { echo "Aborted."; exit 1; }
fi

echo "Stopping app services..."
"${COMPOSE[@]}" stop "${APP_SERVICES[@]}"
"${COMPOSE[@]}" up -d postgres redis

echo "Restoring database..."
"${COMPOSE[@]}" exec -T postgres sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' \
  < "$work/db.dump"

echo "Restoring files..."
"${COMPOSE[@]}" run --rm -T --no-deps --entrypoint sh backend -c \
  'find /data/files -mindepth 1 -delete && tar -C /data/files -xf -' < "$work/files.tar"

echo "Starting app services..."
"${COMPOSE[@]}" up -d
echo "Restore complete. Check: curl -s http://localhost/api/v1/health"
