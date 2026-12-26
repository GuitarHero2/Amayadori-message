#!/usr/bin/env bash
# Amayadori-messages Linux startup script
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "Virtual environment not found. Running ./install.sh first..."
  ./install.sh
fi

if [ ! -f "web/dist/index.html" ] && [ -f "web/package.json" ] && command -v npm >/dev/null 2>&1; then
  echo "Building web interface..."
  (
    cd web
    [ -d node_modules ] || npm install
    npm run build
  )
fi

HOST="${AMAYADORI_MSG_HOST:-127.0.0.1}"
PORT="${AMAYADORI_MSG_PORT:-8770}"
echo "Starting Amayadori-messages on http://${HOST}:${PORT} ..."
exec .venv/bin/python -m amayadori_messages.main
