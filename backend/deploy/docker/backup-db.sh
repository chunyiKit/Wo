#!/usr/bin/env bash
# Daily PostgreSQL backup for Mac containerized Wo backend.
# Usage: bash backend/deploy/docker/backup-db.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
BACKUP_DIR="$BACKEND_DIR/.runtime/backups"
KEEP_DAYS="${WO_BACKUP_KEEP_DAYS:-14}"

mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT_FILE="$BACKUP_DIR/wo-${STAMP}.dump"

DOCKER="${DOCKER_BIN:-$(command -v docker || echo "$HOME/.orbstack/bin/docker")}"
"$DOCKER" exec wo-prod-db pg_dump -U wo -d wo -Fc > "$OUT_FILE"
find "$BACKUP_DIR" -name 'wo-*.dump' -type f -mtime "+${KEEP_DAYS}" -delete
echo "Backup saved: $OUT_FILE ($(du -h "$OUT_FILE" | awk '{print $1}'))"
