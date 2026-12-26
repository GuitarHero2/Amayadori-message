# Installing & Hosting Amayadori-messages

## Requirements

- **Python 3.12** (installed automatically via `uv` if missing)
- **Node.js 20+ / npm** (to build the web UI into `web/dist/`)
- **Google Cloud OAuth Desktop credentials** (`gmail.readonly` scope only)

> **Platform status:** **Windows** and **Linux** are supported with dedicated installers and launchers. **macOS** uses portable scripts (`install.sh` / `start.sh`) and may work best-effort, but has not been tested on real macOS hardware.

---

## Windows

```powershell
git clone https://github.com/GuitarHero2/Amayadori-message.git
cd Amayadori-message
.\install.ps1
```

Optional local translation sidecar (NLLB-200 + LibreTranslate in an isolated `.venv-libretranslate`):

```powershell
.\install.ps1 -WithLibreTranslate
```

Start the server:

```powershell
.\start.ps1
```

Open `http://127.0.0.1:8770` and create your first **admin account** (password-hashed with `scrypt`). You can still unlock using `AMAYADORI_MSG_ADMIN_KEY` from `.env` at any time.

---

## Linux

```bash
git clone https://github.com/GuitarHero2/Amayadori-message.git
cd Amayadori-message
./install.sh
```

With optional local translation sidecar:

```bash
./install.sh --with-libretranslate
```

Start the server:

```bash
./start.sh
```

> On Linux, the installer writes `AMAYADORI_MSG_SECRETS_BACKEND=key` plus a random `AMAYADORI_MSG_SECRETS_KEY` to `.env`, so OAuth tokens and other secrets are encrypted with AES-256-GCM (`AMENC1`). `.env` and `data/secrets/` are created with `chmod 600` / `chmod 700`. **Back up `.env`:** without the key, stored tokens can't be decrypted (re-authorizing Gmail fixes it). If `SECRETS_BACKEND=key` is set but `SECRETS_KEY` is empty, the server refuses to start. `SECRETS_BACKEND=file` stores secrets as plaintext and logs a warning at startup.
>
> Mail content (`data/raw/`, `data/attachments/`, `data/messages.db`) is **not** encrypted by the app. Use full-disk encryption (LUKS, BitLocker, FileVault) for that.

### Running as a systemd service (Linux)

Copy and customize [deploy/amayadori-messages.service](../deploy/amayadori-messages.service):

```bash
sudo cp deploy/amayadori-messages.service /etc/systemd/system/amayadori-messages@.service
sudo systemctl enable --now amayadori-messages@$USER
```

Adjust `WorkingDirectory` and `ExecStart` if you installed somewhere other than `/opt/amayadori-messages`.

---

## Remote Access (HTTPS Recommended)

By default, Amayadori-messages binds **strictly to `127.0.0.1:8770`** and enforces `TrustedHostMiddleware` (blocking DNS rebinding).

To access it remotely safely:

1. **Best option:** Put it behind **Tailscale** (private mesh VPN) or a **reverse proxy with HTTPS** (Caddy, Nginx, or Cloudflare Tunnel) — avoid exposing raw HTTP directly to the internet.
2. Update `.env` with your allowed hostname / origin:

```env
AMAYADORI_MSG_TRUSTED_HOSTS=["127.0.0.1","localhost","::1","mail.example.com"]
AMAYADORI_MSG_CORS_ORIGINS=["https://mail.example.com"]
AMAYADORI_MSG_ALLOW_SELF_REGISTRATION=false
```

3. **First-run protection:** Creating the initial admin account is restricted to loopback (`127.0.0.1` / `::1`) unless `AMAYADORI_MSG_ADMIN_KEY` is provided in the registration form.
4. Keep `AMAYADORI_MSG_ALLOW_SELF_REGISTRATION=false`, enable optional **Two-factor authentication (TOTP)** under **Settings → API & Keys**, and create additional accounts (read-only or admin, optionally tag-scoped) inside **Settings → API & Keys → User Accounts**.
5. **Optional v0.2.0 hardening flags in `.env`:**

```env
# Only trust X-Forwarded-For / X-Forwarded-Proto from your reverse proxy IP.
# Setting this also auto-disables /docs, /redoc, and /openapi.json.
AMAYADORI_MSG_TRUSTED_PROXIES=["127.0.0.1"]
# Docs are auto-disabled on non-loopback hosts or when TRUSTED_PROXIES is set.
# Set explicitly if your tunnel doesn't use TRUSTED_PROXIES (e.g. Tailscale Serve).
AMAYADORI_MSG_ENABLE_DOCS=false
# Make archive immutable (block local message deletion via UI/API)
AMAYADORI_MSG_ALLOW_DELETE=false
# Rate limit & max JSON body size (defaults: 240 req/min, 1 MB)
AMAYADORI_MSG_RATE_LIMIT_PER_MIN=240
AMAYADORI_MSG_MAX_REQUEST_BYTES=1048576
```

---

## Connecting Gmail (`gmail.readonly`)

1. In Google Cloud Console, enable the **Gmail API** and create an **OAuth 2.0 Desktop Client** with redirect URI support for loopback (`http://127.0.0.1:<port>/api/v1/accounts/oauth/gmail/callback`).
2. Save the downloaded JSON to `data/secrets/gmail_credentials.json`.
3. In the web UI, open **Settings → Accounts → Add Gmail** (or run `scripts/authorize_gmail.py`).

Only the **`https://www.googleapis.com/auth/gmail.readonly`** scope is ever requested.

> **OAuth "Testing" mode gotcha:** If your Google Cloud OAuth consent screen is left in **Testing** publishing status, Google expires refresh tokens after **7 days**, and sync will stop until you click **Re-authorize**. For a personal archive, add your address under *Test users* and switch the app to **In production** (you can skip verification for personal use; Google will show an "unverified app" warning you can click through), or re-authorize weekly.

---

## Backups & Migrating Machines

- Because SQLite runs in **WAL mode**, use **Settings → Archive & Logos → Backup DB** (or `POST /api/v1/admin/backup`) rather than copying `data/messages.db` directly while the server is running. Backups are written via `VACUUM INTO` to `data/backups/messages-YYYYMMDD-HHMMSS.db`.
- For a full archive backup (while stopped), copy the entire `data/` directory (`messages.db`, `raw/`, `attachments/`, `logos/`).
- **Windows DPAPI note:** On Windows, OAuth tokens in `data/secrets/` are encrypted with DPAPI tied to your Windows user profile. When migrating to another PC, copy `data/` and click **Re-authorize** on each Gmail account.
