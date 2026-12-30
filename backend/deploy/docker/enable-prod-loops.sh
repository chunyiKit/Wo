#!/usr/bin/env bash
# Switch local Mac container from dual-run mode (background reminders/push off)
# to primary production mode (all reminders/push on, WeChat still deprecated/off).
# Run this ONLY after stopping wo-backend on the old server (or disabling its
# reminders) so notifications and auto-accounting do not fire twice.
set -euo pipefail

DOCKER="${DOCKER_BIN:-$HOME/.orbstack/bin/docker}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
RUNTIME_DIR="$BACKEND_DIR/.runtime"

if [[ ! -f "$RUNTIME_DIR/app.env.cutover" ]]; then
    echo "Missing $RUNTIME_DIR/app.env.cutover" >&2
    exit 1
fi

cp "$RUNTIME_DIR/app.env" "$RUNTIME_DIR/app.env.dualrun.bak"
cp "$RUNTIME_DIR/app.env.cutover" "$RUNTIME_DIR/app.env"
chmod 600 "$RUNTIME_DIR/app.env" "$RUNTIME_DIR/app.env.dualrun.bak"

"$DOCKER" compose -f "$BACKEND_DIR/docker-compose.prod.yml" up -d --force-recreate backend
echo "==> Production background loops & push enabled on Mac container."
