#!/usr/bin/env bash
# Amayadori-messages Linux Installer (portable POSIX/bash; macOS is untested)
# Usage: ./install.sh [--with-libretranslate]
set -euo pipefail

cd "$(dirname "$0")"

WITH_LT=0
for arg in "$@"; do
  case "$arg" in
    --with-libretranslate) WITH_LT=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--with-libretranslate]"
      exit 0
      ;;
  esac
done

echo "=== Amayadori-messages (Linux Installer) ==="
if [ "$(uname -s)" = "Darwin" ]; then
  echo "Note: macOS is not officially tested yet. Continuing best-effort."
fi

# 1. Ensure uv is installed
if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv package manager..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

# 2. Create Python 3.12 virtualenv & install package
if [ ! -x ".venv/bin/python" ]; then
  echo "Creating Python 3.12 virtual environment..."
  uv venv .venv --python 3.12
fi
echo "Installing Amayadori-messages backend dependencies..."
uv pip install --python ".venv/bin/python" -e ".[dev]"

# 3. Generate .env with restricted permissions (chmod 600) if missing.
#    Secrets are encrypted at rest with AES-256-GCM using a random SECRETS_KEY.
if [ ! -f ".env" ]; then
  KEY="$(.venv/bin/python -c 'import secrets; print("am_" + secrets.token_urlsafe(32))')"
  SECRETS_KEY="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(48))')"
  : > .env
  chmod 600 .env
  cat > .env <<EOF
AMAYADORI_MSG_HOST=127.0.0.1
AMAYADORI_MSG_PORT=8770
AMAYADORI_MSG_ADMIN_KEY=$KEY
AMAYADORI_MSG_USER_NAME=User
AMAYADORI_MSG_SECRETS_BACKEND=key
AMAYADORI_MSG_SECRETS_KEY=$SECRETS_KEY
AMAYADORI_MSG_ALLOW_SELF_REGISTRATION=false
EOF
  chmod 600 .env
  echo "Generated .env (chmod 600) with a random AMAYADORI_MSG_ADMIN_KEY and AMAYADORI_MSG_SECRETS_KEY."
  echo "Back up .env: without AMAYADORI_MSG_SECRETS_KEY, stored OAuth tokens cannot be decrypted."
else
  echo "Keeping existing .env file."
fi

# Ensure data/secrets exists with private permissions
mkdir -p data/secrets
chmod 700 data/secrets

# 4. Build the web UI (requires Node.js / npm)
if [ -f "web/package.json" ] && command -v npm >/dev/null 2>&1; then
  echo "Building web UI..."
  (
    cd web
    npm ci || npm install
    npm run build
  )
else
  echo "Warning: Node.js/npm not found — skipping web UI build."
  echo "Install Node.js 20+ and run: cd web && npm install && npm run build"
fi

# 5. Optional local LibreTranslate + NLLB-200 sidecar environment
if [ "$WITH_LT" -eq 1 ]; then
  chmod +x scripts/setup_libretranslate.sh
  ./scripts/setup_libretranslate.sh
fi

chmod +x start.sh scripts/setup_libretranslate.sh 2>/dev/null || true

echo ""
echo "Installation complete!"
echo "Next steps:"
echo "  1. Run ./start.sh"
echo "  2. Open http://127.0.0.1:8770 and create your admin account"
echo "  3. Add your Gmail OAuth credentials in Settings -> Accounts"
echo "  (Optional systemd service template: deploy/amayadori-messages.service)"
echo "  (Docs: docs/INSTALL.md and docs/API.md)"
