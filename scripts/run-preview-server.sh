#!/usr/bin/env bash
# Foreground launcher; run inside tmux so Ctrl+C stops the server.
set -euo pipefail
preview_root="${SERVER_WATCH_PREVIEW_ROOT:-/data/czy/server-watch-gpu-mail-test}"
node_bin="${SERVER_WATCH_NODE_BIN:-/data/czy/server-watch/runtime/node/bin/node}"
test -r "$preview_root/preview.env"
test -x "$node_bin"
cd "$preview_root/app"
# Process environment takes precedence over Node's --env-file values.
export HOST="${SERVER_WATCH_LISTEN_HOST:-0.0.0.0}"
export PORT="${SERVER_WATCH_LISTEN_PORT:-3031}"
exec "$node_bin" --env-file="$preview_root/preview.env" --import tsx server/index.ts
