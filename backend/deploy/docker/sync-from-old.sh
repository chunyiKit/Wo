#!/usr/bin/env bash
# Re-sync PostgreSQL `wo` database and `/var/lib/wo/storage` from the legacy
# server into the local Mac containerized Wo backend (for final cutover before
# stopping the old server).
#
# Usage: WO_OLD_SSH_HOST=ubuntu@<old-ip> bash backend/deploy/docker/sync-from-old.sh [--stop-old]
set -euo pipefail

OLD_HOST="${WO_OLD_SSH_HOST:?Set WO_OLD_SSH_HOST (e.g. ubuntu@old-server-ip)}"
DOCKER="${DOCKER_BIN:-$HOME/.orbstack/bin/docker}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
RUNTIME_DIR="$BACKEND_DIR/.runtime"
STAMP="$(date +%Y%m%d-%H%M%S)"
DUMP_FILE="$RUNTIME_DIR/backups/wo-sync-${STAMP}.dump"

STOP_OLD=false
if [[ "${1:-}" == "--stop-old" ]]; then
    STOP_OLD=true
fi

mkdir -p "$RUNTIME_DIR/backups" "$RUNTIME_DIR/storage"

if [[ "$STOP_OLD" == "true" ]]; then
    echo "==> Stopping wo-backend on $OLD_HOST before final snapshot..."
    ssh "$OLD_HOST" 'sudo -n systemctl stop wo-backend.service'
fi

echo "==> Dumping PostgreSQL database 'wo' from $OLD_HOST..."
ssh "$OLD_HOST" 'sudo -n -u postgres pg_dump -d wo -Fc --no-owner --no-acl' > "$DUMP_FILE"
ls -lh "$DUMP_FILE"

echo "==> Syncing /var/lib/wo/storage from $OLD_HOST..."
ssh "$OLD_HOST" 'sudo -n tar -C /var/lib/wo/storage -cf - .' | tar -C "$RUNTIME_DIR/storage" -xf -

echo "==> Stopping local backend container during DB restore..."
"$DOCKER" compose -f "$BACKEND_DIR/docker-compose.prod.yml" stop backend

echo "==> Restoring database into wo-prod-db..."
"$DOCKER" exec -i wo-prod-db pg_restore -U wo -d wo --clean --if-exists --no-owner --no-acl < "$DUMP_FILE"

echo "==> Starting local backend container and running alembic upgrade head..."
"$DOCKER" compose -f "$BACKEND_DIR/docker-compose.prod.yml" up -d backend
"$DOCKER" exec wo-prod-backend /app/.venv/bin/alembic upgrade head

echo "==> Done! Verify: curl -sf http://127.0.0.1:8000/api/v1/health"
