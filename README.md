# Amayadori-messages / 雨宿りメッセージ

A self-hosted, **read-only** multilingual email archive server (like **Jellyfin / Navidrome, but for your email**):

- **Strict Gmail read-only sync** (`gmail.readonly` OAuth2): `history.list` incremental sync, resumable backfill, token-bucket quota pacing, and per-account sync schedules.
- **Immutable archive + rebuildable index:** gzip-compressed raw `.eml.gz` (`data/raw/`), SHA-256 deduplicated attachments (`data/attachments/`), and SQLite WAL + FTS5 `trigram`.
- **Smart folders & Inbox categories:** `Inbox` (`Primary` / `Promotions` / `Social` / `Updates`), `Starred`, `Important`, `Purchases`, `All Mail`, and isolated `Spam`, plus local custom filter rules and local-only deletion with sync tombstones.
- **Multilingual search & local translation:** accent-folded search (`en`, `es`, `sv`, `ja` + CJK fallback), DOM-preserving HTML translation with pluggable backends (`NLLB-200` CTranslate2, `LibreTranslate`, `OpenAI-compatible` local LLMs, `DeepL`).
- **Sender branding:** live BIMI DNS resolution (XML-allowlisted SVGs) + optional favicon fallback cached locally.
- **User accounts + scoped API keys:** `scrypt`-hashed accounts with session cookies (`HttpOnly`, `SameSite=Strict`), brute-force throttling, first-run admin bootstrap protection, per-user/per-key read-only scopes, `TrustedHostMiddleware`, and CSRF origin guards.
- **Built-in APIs & MCP:** `/api/v1` REST API (`/docs` OpenAPI), real-time SSE (`/api/v1/events/stream`), and `/mcp` JSON-RPC 2.0 endpoint for LLMs with prompt-injection Unicode sanitization.
- **10-language dusk-rain web UI** served directly by FastAPI (desktop 3-pane + mobile full-bleed).

## Quick start

### Windows (PowerShell)

```powershell
.\install.ps1
.\start.ps1
```

*(Add `-WithLibreTranslate` to also install the isolated local translation runtime.)*

### Linux (bash)

```bash
chmod +x install.sh start.sh scripts/setup_libretranslate.sh
./install.sh
./start.sh
```

*(Add `--with-libretranslate` for local translation. macOS uses the same POSIX scripts best-effort and is currently untested.)*

Then open `http://127.0.0.1:8770` and create your admin account.

## Documentation

- [Installation, Linux/systemd & Remote HTTPS Hosting](docs/INSTALL.md)
- [REST, SSE & MCP API Reference](docs/API.md)
- Interactive Swagger UI when running: `http://127.0.0.1:8770/docs`
