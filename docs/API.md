# Amayadori-messages API Reference

Interactive OpenAPI documentation (Swagger UI) is served live when docs are enabled. By default (`AMAYADORI_MSG_ENABLE_DOCS` unset), they're enabled only when the server binds to a loopback address and no `AMAYADORI_MSG_TRUSTED_PROXIES` are configured:

```text
http://127.0.0.1:8770/docs
```

Set `AMAYADORI_MSG_ENABLE_DOCS=true` or `false` in `.env` to override the automatic behavior. When disabled, `/docs`, `/redoc`, and `/openapi.json` return `404`.

All endpoints live under `/api/v1` unless noted (`/mcp` and `/docs`).

> **API hardening defaults (v0.2.0):** Per-IP/per-key sliding-window rate limiting (`AMAYADORI_MSG_RATE_LIMIT_PER_MIN=240`, skipped on `/api/v1/events/stream`, returns `429` + `Retry-After`), JSON body size cap (`AMAYADORI_MSG_MAX_REQUEST_BYTES=1048576` → `413`), redacted `500` error responses, and baseline security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `HSTS` on HTTPS, and SPA CSP).

---

## Authentication

Three methods are supported:

1. **User session cookie (`amayadori_session`)** — created via `/api/v1/auth/login` or `/api/v1/auth/register`. Stored as a SHA-256 hash in SQLite (`user_sessions`, 30-day TTL). Cookies use `HttpOnly`, `SameSite=Strict`, and `Secure` when served over HTTPS.
2. **Bearer token** — `Authorization: Bearer am_...` (API key) or `Authorization: Bearer am_sess_...` (session token).
3. **API key header** — `X-API-Key: am_...`.

> Cookie-authenticated write requests (`POST`, `PUT`, `PATCH`, `DELETE`) enforce `Sec-Fetch-Site` and `Origin` checks against CSRF. Header-authenticated API clients (`Authorization` / `X-API-Key`) without an `Origin` header are unaffected.

### Auth & User Endpoints

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Public | Health check & server version |
| `GET` | `/api/v1/auth/status` | Public | `{ has_users, registration_open, bootstrap_allowed }` |
| `POST` | `/api/v1/auth/register` | Conditional | Creates first `admin` when 0 users exist (loopback only, or supply `admin_key`). Afterwards requires admin or `AMAYADORI_MSG_ALLOW_SELF_REGISTRATION=true` (creates `read` user). |
| `POST` | `/api/v1/auth/login` | Public | `{ username, password, totp_code? }` (rate-limited: 6 failures / 5 min per IP+username; returns `401 {"detail": "totp_required"}` when 2FA is enabled) |
| `POST` | `/api/v1/auth/session` | Public | `{ api_key }` — exchange an API key for a browser session cookie |
| `DELETE` | `/api/v1/auth/session` | Any | Revokes current session token (if user session) and clears cookie |
| `GET` | `/api/v1/auth/me` | Any | Current `AuthIdentity` (`id`, `name`, `role`, `auth_type`, `username`, `totp_enabled`, scopes) |
| `POST` | `/api/v1/auth/change-password` | User | `{ current_password, new_password }` — revokes other active sessions |
| `GET` | `/api/v1/auth/sessions` | User | List active sessions for the signed-in user |
| `DELETE` | `/api/v1/auth/sessions/{token_prefix}` | User | Revoke one of your active sessions |
| `POST` | `/api/v1/auth/2fa/setup` | User | Generate a pending RFC 6238 TOTP secret and `otpauth://` URI |
| `POST` | `/api/v1/auth/2fa/enable` | User | `{ code }` — verify TOTP code, enable 2FA, and return 8 one-time recovery codes |
| `POST` | `/api/v1/auth/2fa/disable` | User | `{ password, code }` — verify password + TOTP/recovery code and disable 2FA |

### Admin User Management

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/users` | List all user accounts |
| `POST` | `/api/v1/users` | Create a user (`username`, `password`, `display_name`, `role`: `"admin" \| "read"`, `account_scope`, `tag_scope`) |
| `PATCH` | `/api/v1/users/{user_id}` | Update `display_name`, `role`, `enabled`, `password`, or scopes (blocks disabling/demoting last enabled admin) |
| `DELETE` | `/api/v1/users/{user_id}` | Delete user (blocks deleting last enabled admin) |

### Scoped API Keys

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/api-keys` | List API keys (admin) |
| `POST` | `/api/v1/api-keys` | Create scoped key (`name`, `role`: `"admin" \| "read"`, `account_scope`, `tag_scope`, optional `expires_in_days`). Plaintext secret is returned once; expired keys return `401`. |
| `DELETE` | `/api/v1/api-keys/{key_id}` | Revoke API key (admin) |

---

## Messages, Smart Folders & Search

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/messages` | Any | Search & list messages (compact summaries by default) |
| `GET` | `/api/v1/messages/{id}` | Any | Full message detail (`body_format=markdown\|plain\|none`, `max_chars`) |
| `GET` | `/api/v1/threads/{thread_id}` | Any | Chronological thread view |
| `GET` | `/api/v1/messages/{id}/raw` | Any | Download original RFC 5322 `.eml` |
| `GET` | `/api/v1/messages/{id}/html` | Any | Sanitized, CSP-locked HTML preview (`allow_remote_images`, `translate_to`, `translate_from`) |
| `GET` | `/api/v1/attachments/{id}` | Any | Download attachment (sanitized filename, forced `attachment`, `nosniff` + `sandbox` CSP, `X-Dangerous-Attachment: true` on active/executable types) |
| `PATCH` | `/api/v1/messages/{id}/flags` | Admin | Set `in_inbox`, `is_starred`, `important_override`, `spam_override` |
| `POST` | `/api/v1/messages/bulk-flags` | Admin | Bulk update flags by `message_ids` or `thread_ids` |
| `DELETE` | `/api/v1/messages/{id}` | Admin | Delete locally + record tombstone (never deletes in Gmail; returns `403` when `AMAYADORI_MSG_ALLOW_DELETE=false`) |
| `POST` | `/api/v1/messages/bulk-delete` | Admin | Bulk local delete + tombstones (returns `403` when `AMAYADORI_MSG_ALLOW_DELETE=false`) |

### Query Parameters for `GET /api/v1/messages`

- `q`: multilingual search (`日本語`, `español`, `svenska`, English) plus structured operators:
  - `from:amazon`, `tag:receipt`, `label:INBOX`, `account:you@gmail.com`, `has:attachment`, `after:2026-01-01`, `before:2026-12-31`
- `folder`: `all_mail` | `inbox` | `starred` | `important` | `purchases` | `spam`
- `category`: `primary` | `promotions` | `social` | `updates`
- `account_id`, `tag`, `gmail_label`, `has_attachments`
- `exact_diacritics`: `true` to match accents strictly (`får` vs `far`)
- `group_by_thread`: `true` to collapse conversations into one row
- `include_body`, `body_format` (`markdown` | `plain` | `none`), `max_chars` (token bounding for LLMs)
- `limit` (1–200), `offset`

### Example (`curl`)

```bash
curl -H "Authorization: Bearer am_..." \
  "http://127.0.0.1:8770/api/v1/messages?folder=purchases&limit=10"
```

---

## Tags, Filter Rules & Accounts

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/tags` | Any | List tags with counts |
| `POST` | `/api/v1/messages/{id}/tags` | Admin | Add local tags |
| `DELETE` | `/api/v1/messages/{id}/tags/{tag}` | Admin | Remove local tag |
| `GET` | `/api/v1/rules` | Any | List filter rules |
| `POST` | `/api/v1/rules` | Admin | Create rule (regexes are validated against catastrophic backtracking / ReDoS, max 200 chars) |
| `PATCH` | `/api/v1/rules/{id}` | Admin | Update/toggle rule (same regex safety guard) |
| `DELETE` | `/api/v1/rules/{id}` | Admin | Delete rule |
| `POST` | `/api/v1/rules/rerun` | Admin | Re-run all enabled rules across the archive |
| `GET` | `/api/v1/accounts` | Any | List connected Gmail mailboxes |
| `PATCH` | `/api/v1/accounts/{id}` | Admin | Update `display_name`, `enabled`, `sync_interval_seconds` (10–3600), or `use_global_sync_interval` |
| `POST` | `/api/v1/accounts/oauth/gmail/start` | Admin | Start read-only Gmail OAuth2 loopback flow |
| `POST` | `/api/v1/sync/trigger` | Admin | Trigger immediate sync |
| `GET` / `PUT` | `/api/v1/settings/sync` | Any / Admin | Global default sync interval |

---

## Translation & Sender Logos

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` / `PUT` | `/api/v1/settings/translator` | Any / Admin | Configure `off` / `nllb` / `libretranslate` / `openai_compat` / `deepl` |
| `POST` | `/api/v1/messages/{id}/translate` | Any | Translate subject & plain body (SQLite cached per provider + normalized model + version) |
| `GET` / `POST` | `/api/v1/translator/nllb/{status,start,stop}` | Any / Admin | Manage local NLLB-200 CTranslate2 sidecar |
| `GET` / `POST` | `/api/v1/translator/libretranslate/{status,start,stop}` | Any / Admin | Manage local LibreTranslate sidecar |
| `GET` | `/api/v1/logos/catalog` | Any | Known brands, cached domains, missing domains, stats |
| `GET` | `/api/v1/logos/{domain}?favicon=true` | Any | Cached BIMI/favicon (`nosniff` + `sandbox` CSP) |
| `GET` / `PUT` | `/api/v1/settings/logos` | Any / Admin | Toggle local logo caching |
| `POST` | `/api/v1/logos/clear` | Admin | Clear cached logo files |

---

## Archive Administration & Backups

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/stats` | Any | Totals, storage bytes, `folders`, `inbox_categories`, `top_tags` |
| `POST` | `/api/v1/admin/reindex` | Admin | Rebuild SQLite + FTS5 index from immutable `.eml.gz` files |
| `POST` | `/api/v1/admin/reclassify` | Admin | Re-run 6-folder + category classifier (honors manual overrides) |
| `POST` | `/api/v1/admin/backup` | Admin | Hot WAL-safe SQLite backup via `VACUUM INTO` + SHA-256 manifest JSON (supports `?encrypt=true` via DPAPI or `AMAYADORI_MSG_SECRETS_KEY`) |
| `GET` | `/api/v1/admin/audit-log` | Admin | Recent redacted security audit events (`limit`: 1–200, bounded 5,000-row table) |

---

## Real-Time Events (SSE)

`GET /api/v1/events/stream` emits server-sent events:
`sync.started`, `sync.completed`, `sync.error`, `account.authorized`, `logo.ready`, `message.created`, `message.deleted`, `message.tags_updated`, `message.labels_updated`, `rules.rerun`, `archive.reindexed`, `archive.reclassified`.

---

## MCP Endpoint (LLMs / Agents)

`POST /mcp` speaks **JSON-RPC 2.0** (`initialize`, `tools/list`, `tools/call`), authenticated with the same scoped API keys or session tokens.

Available tools: `search_messages`, `get_message`, `get_thread`, `list_accounts`, `list_tags`, `get_archive_stats`.

Email-returning tool payloads are enclosed in random per-response nonce boundaries (`<<<EMAIL_DATA_<nonce>>>>` … `<<<END_EMAIL_DATA_<nonce>>>>`), stripped of invisible Unicode prompt-injection characters (zero-width characters, Unicode Tag block `U+E0000–U+E007F`, and bidi controls, preserving Japanese `U+3000`), optionally strip URLs (`strip_urls: true`), and log tool calls to `security_events` without email content.

```bash
curl -X POST http://127.0.0.1:8770/mcp \
  -H "Authorization: Bearer am_..." \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_messages","arguments":{"query":"receipt","limit":5}}}'
```
