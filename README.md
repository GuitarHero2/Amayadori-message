<div align="center">

<img src="web/public/icon.svg" alt="Amayadori-messages logo" width="96" height="96" />

# Amayadori-messages
### 雨宿りメッセージ

**A self-hosted, read-only, multilingual archive for your email.**
<br/>
*A little shelter from the rain, but for your inbox.*

[![CI](https://github.com/GuitarHero2/Amayadori-message/actions/workflows/ci.yml/badge.svg)](https://github.com/GuitarHero2/Amayadori-message/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-0.2.0-8a7bd8)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React%2019-20232A?logo=react&logoColor=61DAFB)
![SQLite](https://img.shields.io/badge/SQLite%20FTS5-003B57?logo=sqlite&logoColor=white)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[Features](#-features) ·
[Supported providers](#-supported-providers) ·
[Quick start](#-quick-start) ·
[Configuration](#%EF%B8%8F-configuration) ·
[API & MCP](#-api-sse--mcp) ·
[Security](#-security) ·
[Docs](#-documentation)

</div>

---

> *雨宿り (amayadori)*: sheltering from the rain under an eave until it passes.

Amayadori-messages gives your mail a quiet place to stay. It mirrors your Gmail into an archive **on your own machine**, indexes it for fast multilingual search, and serves it through a web UI, a REST API, and an MCP endpoint for AI agents to access everything from other apps. Right now, it only supports Gmail. It only ever asks Google for **`gmail.readonly`**, so it cannot send, modify, or delete anything in your real mailbox.

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### 📥 Strictly read-only Gmail sync
- OAuth2 with **only** the `gmail.readonly` scope
- Incremental sync via `history.list`, plus a backfill you can stop and resume
- Token-bucket quota pacing and per-account sync intervals
- Several Gmail accounts in one archive

</td>
<td width="50%" valign="top">

### 🗄️ Write-once, portable archive
- Original messages stored as gzip-compressed `.eml.gz` and never modified (only local deletion can remove them; set `ALLOW_DELETE=false` to make the archive strictly immutable)
- Attachments deduplicated by SHA-256
- SQLite (WAL) with an FTS5 `trigram` index that **can always be rebuilt** from the raw files
- Hot backups via `VACUUM INTO`, with a SHA-256 manifest and optional encryption

</td>
</tr>
<tr>
<td valign="top">

### 🗂️ Smart folders & categories
- **Inbox** (Primary · Promotions · Social · Updates), **Starred**, **Important**, **Purchases**, **All Mail**, and a separate **Spam** folder
- A local classifier you can inspect (Important uses a visible score; Purchases checks Schema.org data, then intent signals, then filters out promotions)
- Custom filter rules, tags, and manual overrides
- Local-only deletion with sync tombstones, so deleted mail doesn't come back on the next sync

</td>
<td valign="top">

### 🌐 Multilingual search & translation
- Accent-folded search tuned for **English, Spanish, Swedish, and Japanese**, with a CJK fallback
- Search operators: `from:` `tag:` `label:` `account:` `has:attachment` `after:` `before:`
- HTML emails translate with their layout kept intact
- Pluggable translation backends: **NLLB-200** (CTranslate2, local), **LibreTranslate** (local), **OpenAI-compatible** LLMs, or **DeepL**

</td>
</tr>
<tr>
<td valign="top">

### 🔐 Multi-user & scoped access
- `scrypt`-hashed accounts, optional **TOTP 2FA** with recovery codes
- `admin` / `read` roles, scoped to specific accounts or tags
- Scoped API keys that can expire
- Session management, brute-force throttling, audit log

</td>
<td valign="top">

### 🤖 APIs for humans and agents
- Versioned **REST API** (`/api/v1`) with Swagger UI at `/docs`
- Real-time **Server-Sent Events** stream
- **MCP** (JSON-RPC 2.0) endpoint at `/mcp`, with guards against prompt injection hidden in emails
- Message bodies can be returned as Markdown or plain text, capped to a character limit for LLM context windows

</td>
</tr>
<tr>
<td colspan="2" valign="top">

### 🌧️ Dusk-rain web UI
A React 19 + Vite PWA served directly by FastAPI: three panes on desktop, full-screen on mobile, a rain backdrop, sender logos (resolved from BIMI DNS records, with optional favicon fallback, cached locally), and an interface in **10 languages**: English, Español, Svenska, 日本語, Français, Deutsch, Italiano, Português, 한국어, 中文.

</td>
</tr>
</table>

## 🧭 How it works

```mermaid
flowchart LR
    G["Gmail API<br/>(gmail.readonly)"] -->|"history.list + backfill"| S["Sync service"]
    S --> R[("data/raw/*.eml.gz<br/>write-once")]
    S --> A[("data/attachments/<br/>SHA-256 dedup")]
    R --> I["Parser · Classifier · Rules"]
    I --> DB[("SQLite WAL<br/>+ FTS5 trigram")]
    DB --> API["FastAPI"]
    T["Translators<br/>NLLB · LibreTranslate · LLM · DeepL"] <--> API
    API --> UI["Web UI (React PWA)"]
    API --> REST["REST /api/v1 + SSE"]
    API --> MCP["MCP /mcp → AI agents"]
```

The raw `.eml.gz` files are the source of truth. The database is only an index: if it gets corrupted, or you change classifier rules, you can rebuild it from the raw files.

## 📬 Supported providers

Amayadori-messages is designed around connectors, so new mail sources can plug into the same archive, search, and API. Gmail is the only provider supported today; others are planned.

| Provider | Status | Notes |
| --- | :---: | --- |
| **Gmail** | ✅ Supported | OAuth2 `gmail.readonly`, incremental `history.list` sync, resumable backfill |
| **Generic IMAP** | 🗓️ Planned | Any standard IMAP server (Fastmail, Proton Bridge, self-hosted, etc.), read-only |
| **Local `.eml` / `.mbox` import** | 🗓️ Planned | One-time import of existing exports (Google Takeout, Thunderbird, Apple Mail, etc.) |
| **Outlook / Microsoft 365** | 🗓️ Planned | Microsoft accounts |

> [!TIP]
> Want a provider sooner, or one that isn't listed? [Open an issue](https://github.com/GuitarHero2/Amayadori-message/issues) and say so.

## 🚀 Quick start

### Prerequisites

| Requirement | Notes |
| --- | --- |
| **Python 3.11+** | The installers use [`uv`](https://github.com/astral-sh/uv) to set up Python 3.12 automatically |
| **Node.js 20+ / npm** | Needed to build the web UI into `web/dist/` |
| **Google Cloud OAuth client** | Desktop app credentials with the Gmail API enabled ([guide](docs/INSTALL.md#connecting-gmail-gmailreadonly)) |

### Windows (PowerShell)

```powershell
git clone https://github.com/GuitarHero2/Amayadori-message.git
cd Amayadori-message
.\install.ps1          # add -WithLibreTranslate for local translation
.\start.ps1
```

### Linux (bash)

```bash
git clone https://github.com/GuitarHero2/Amayadori-message.git
cd Amayadori-message
./install.sh           # add --with-libretranslate for local translation
./start.sh
```

> [!NOTE]
> macOS should work with the same POSIX scripts, but it hasn't been tested on real hardware yet.

### First run

1. Open **http://127.0.0.1:8770** and create your **admin account**. For safety, the first admin can only be created from localhost.
2. Save your Google OAuth client JSON as `data/secrets/gmail_credentials.json`.
3. Go to **Settings → Accounts → Add Gmail** and authorize. Sync starts automatically.

The installer creates a `.env` with a random `AMAYADORI_MSG_ADMIN_KEY`, which also works as a recovery key. On Linux it also generates an `AMAYADORI_MSG_SECRETS_KEY` that encrypts your OAuth tokens. **Back up `.env`:** without that key, the stored tokens can't be decrypted.

## ⚙️ Configuration

All settings are environment variables prefixed with `AMAYADORI_MSG_`, read from `.env`. See [`.env.example`](.env.example) for the full list.

| Variable | Default | Purpose |
| --- | --- | --- |
| `HOST` / `PORT` | `127.0.0.1` / `8770` | Bind address (loopback only by default) |
| `DATA_DIR` | `data` | Archive, index, secrets, and logos |
| `TIMEZONE` / `DEFAULT_UI_LANG` | `Europe/Stockholm` / `en` | Display defaults |
| `ADMIN_KEY` | *(generated)* | Recovery key and remote first-run bootstrap |
| `ALLOW_SELF_REGISTRATION` | `false` | Whether anyone can sign up |
| `ALLOW_DELETE` | `true` | Set to `false` for a strictly immutable archive |
| `ENABLE_DOCS` | *auto* | `/docs`, `/redoc` & `/openapi.json` are on only when `HOST` is loopback **and** no `TRUSTED_PROXIES` are set. Set `true`/`false` to override |
| `RATE_LIMIT_PER_MIN` | `240` | Per-IP / per-key API rate limit |
| `TRUSTED_HOSTS` / `CORS_ORIGINS` | loopback (`:8770`) | Add your domain when hosting remotely |
| `DEV_MODE` | `false` | Also allows the Vite dev server origins (`:5173`). Development only |
| `TRUSTED_PROXIES` | `[]` | IP of your reverse proxy (for `X-Forwarded-*`) |
| `SECRETS_BACKEND` | `dpapi` (Windows) / `key` (Linux installer) | How OAuth tokens and other secrets are stored. `dpapi`: encrypted with Windows DPAPI. `key`: AES-256-GCM using `SECRETS_KEY`. `file`: **plaintext** with `chmod 600` (not recommended) |
| `SECRETS_KEY` | *(generated on Linux)* | Passphrase for the `key` backend and encrypted backups. With `SECRETS_BACKEND=key`, the server **refuses to start** if it's empty |
| `SYNC_INTERVAL_SECONDS` | `45` | Default polling interval |

## 🔌 API, SSE & MCP

Authenticate with a session cookie, `Authorization: Bearer am_...`, or `X-API-Key: am_...`.

**Search your archive:**

```bash
curl -H "Authorization: Bearer am_..." \
  "http://127.0.0.1:8770/api/v1/messages?q=from:amazon%20after:2026-01-01&folder=purchases&limit=10"
```

**Live events:** subscribe to `GET /api/v1/events/stream` for `sync.*`, `message.*`, `archive.*`, and more.

**Let an AI agent read (never write) your mail via MCP:**

```bash
curl -X POST http://127.0.0.1:8770/mcp \
  -H "Authorization: Bearer am_..." \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_messages","arguments":{"query":"receipt","limit":5}}}'
```

MCP tools: `search_messages` · `get_message` · `get_thread` · `list_accounts` · `list_tags` · `get_archive_stats`

To protect agents from instructions hidden in emails, MCP responses wrap email content in random nonce boundaries, strip invisible Unicode characters (zero-width, Tag block, bidi controls), and can optionally remove URLs.

📖 Full reference: **[docs/API.md](docs/API.md)**

## 🛡️ Security

Amayadori-messages stores private mail, so it is locked down by default:

- **Read-only by design:** only `gmail.readonly` is requested, and local deletes never reach Gmail.
- **Loopback-only by default**, with `TrustedHostMiddleware` (blocks DNS rebinding) and CSRF origin checks. API docs turn off automatically on non-loopback or proxied deployments, and dev-server origins are only allowed with `DEV_MODE=true`.
- **Secrets at rest:** OAuth tokens are encrypted with DPAPI on Windows and AES-256-GCM on Linux (the installer generates a `SECRETS_KEY`). A misconfigured `key` backend stops the server instead of silently falling back to plaintext, and if secrets would be stored in plaintext (`file` backend), the server logs a warning at startup. Passwords, sessions, and API keys are stored only as hashes.
- **Mail content isn't encrypted by the app:** `data/raw/`, `data/attachments/`, and `data/messages.db` are plaintext on disk, so standard SQLite/FTS5 tools keep working. Use full-disk encryption (BitLocker, LUKS, or FileVault) to protect them, and on Windows optionally set `ENFORCE_DATA_ACL=true` to limit `data/` to your user account.
- **Isolated email rendering:** HTML mail runs in a sandboxed iframe with a strict CSP. Punycode and mismatched links get a warning, and risky attachments are always downloaded instead of opened.
- **SSRF-hardened logo fetching:** HTTPS on port 443 only, private and loopback IPs blocked, every redirect re-checked, and SVGs filtered through an allowlist.
- **CI** runs `pytest`, `pip-audit`, `npm audit`, and a `gitleaks` secret scan on every push.

> [!IMPORTANT]
> For remote access, put the server behind **HTTPS**, for example [Tailscale](https://tailscale.com/), Caddy, Nginx, or Cloudflare Tunnel. Never expose raw HTTP to the internet. Keep `ALLOW_SELF_REGISTRATION=false` and set `TRUSTED_PROXIES` to your proxy's IP only. If your proxy or tunnel doesn't send `X-Forwarded-*` headers (for example, Tailscale Serve without `TRUSTED_PROXIES`), set `ENABLE_DOCS=false` explicitly. See [Remote access](docs/INSTALL.md#remote-access-https-recommended).

Full details: **[SECURITY.md](SECURITY.md)**. Please report vulnerabilities privately through GitHub Security Advisories.

## 🧰 Operations

| Task | How |
| --- | --- |
| Run as a Linux service | [`deploy/amayadori-messages.service`](deploy/amayadori-messages.service) (systemd, hardened) |
| Hot backup | **Settings → Archive & Logos → Backup DB** or `POST /api/v1/admin/backup` |
| Rebuild index from raw mail | `python scripts/reindex.py` or `POST /api/v1/admin/reindex` |
| Re-run classifier | `POST /api/v1/admin/reclassify` (keeps your manual overrides) |
| Authorize Gmail from the CLI | `python scripts/authorize_gmail.py` |
| Move to a new machine | Stop the server and copy `data/` and `.env`. **Windows:** click **Re-authorize** on each Gmail account, because DPAPI tokens only work under the Windows user that created them. **Linux:** with `SECRETS_BACKEND=key` (the default from the installer) or encrypted backups, bring the same `SECRETS_KEY` from `.env`, or the tokens can't be decrypted. `file` secrets work as-is |

## 🧑‍💻 Development

```bash
# Backend (editable install + test deps)
uv venv .venv --python 3.12
uv pip install -e ".[dev]"
pytest -v

# Frontend (Vite dev server on :5173; set AMAYADORI_MSG_DEV_MODE=true in .env so the backend accepts its origin)
cd web
npm install
npm run dev
```

<details>
<summary><b>Project layout</b></summary>

```text
amayadori-messages/
├── src/amayadori_messages/
│   ├── api/                 # REST routes, MCP JSON-RPC, auth deps
│   ├── connectors/gmail.py  # Read-only Gmail connector
│   ├── sync_service.py      # Incremental sync + backfill scheduler
│   ├── storage.py           # Immutable .eml.gz + attachment blob store
│   ├── db.py / repository.py# SQLite WAL + FTS5 index
│   ├── classifier.py        # Folder & category classifier
│   ├── rules.py             # Custom filter rules
│   ├── translator.py        # NLLB / LibreTranslate / LLM / DeepL
│   ├── logos.py / brands.py # BIMI + favicon sender branding
│   └── security.py          # Hashing, secrets, sanitization, guards
├── web/                     # React 19 + Vite + TypeScript PWA
├── scripts/                 # Gmail auth, reindex, translation sidecars
├── deploy/                  # systemd unit
├── docs/                    # INSTALL.md, API.md
└── tests/                   # pytest suite
```

</details>

## 📚 Documentation

- 📦 [Installation, systemd & remote HTTPS hosting](docs/INSTALL.md)
- 🔌 [REST, SSE & MCP API reference](docs/API.md)
- 🛡️ [Security policy](SECURITY.md)
- 🧪 Interactive Swagger UI: `http://127.0.0.1:8770/docs` (while running)

## 🤝 Contributing

Issues and pull requests are welcome. Before opening a PR, please:

1. Run `pytest -v` and `npm run build` in `web/`.
2. Never commit `.env`, `data/`, `*.db`, or any `*token*.json` / `*credentials*.json` files. CI runs `gitleaks` and will flag them.

## 📄 License

Released under the [MIT License](LICENSE) © 2026 Kobayashi Nozomi.

<div align="center">
<sub>☔ Made for everyone waiting out the rain.</sub>
</div>
