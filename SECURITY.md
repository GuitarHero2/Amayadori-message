# Security Policy

Amayadori-messages stores private email archives and read-only Gmail OAuth tokens.

## Security Model

- **Read-only Gmail scope:** Only `https://www.googleapis.com/auth/gmail.readonly` is ever requested.
- **Passwords & sessions:** Passwords use stdlib `scrypt` (`n=16384, r=8, p=1`); session tokens (`am_sess_...`) and API keys (`am_...`) are stored solely as SHA-256 hashes. Browser cookies use `HttpOnly`, `SameSite=Strict`, and `Secure` over HTTPS (including trusted reverse proxies).
- **Optional 2FA:** Users can enable RFC 6238 TOTP authenticator-app 2FA with one-time recovery codes.
- **Secrets & data at rest:** Windows uses **DPAPI** (`AMDPAPI1`); Linux/headless setups use **AES-256-GCM** (`AMENC1`) via `AMAYADORI_MSG_SECRETS_KEY` (the Linux installer generates one). With `SECRETS_BACKEND=key`, the server refuses to start without a key rather than silently writing plaintext, and the `file` backend (plaintext, `chmod 600`) logs a startup warning. SQLite runs with `PRAGMA secure_delete = ON`. Hot backups emit a SHA-256 manifest JSON and support optional encryption (`POST /api/v1/admin/backup?encrypt=true`). For full at-rest protection of `messages.db` and `.eml.gz` blobs without breaking standard SQLite/FTS5 portability, use **BitLocker** (Windows), **LUKS** (Linux), or **FileVault** (macOS) and optionally set `AMAYADORI_MSG_ENFORCE_DATA_ACL=true` to lock Windows NTFS ACLs on `data/` to your user account.
- **Email & attachment isolation:** HTML emails render inside `sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"` (no `allow-same-origin`) with `default-src 'none'`, `frame-ancestors 'self'`, `X-Frame-Options: SAMEORIGIN`, and a per-response nonce resize script. Punycode (`xn--`) and domain-mismatch links display inline warning tags. `.eml.gz` reads and MIME parsing enforce size/part/depth bounds. Attachments sanitize paths, bidi controls (`U+202E`), and Windows reserved names, forcing `Content-Disposition: attachment` and `X-Dangerous-Attachment: true` for active/executable types.
- **Classifier & SSRF hardening:** `Authentication-Results` accepts only the topmost header from a trusted Google `authserv-id` (`*.google.com`). BIMI/logo downloads enforce `https://`, port `443`, no userinfo, CGNAT/private/loopback/IPv4-mapped-IPv6 blocking, manual step-by-step redirect revalidation, and SVG node/depth caps with XML tag/attribute allowlisting.
- **LLM / MCP prompt-injection guard:** `/mcp` responses wrap email data inside random per-response nonce boundaries (`<<<EMAIL_DATA_<nonce>>>>`), strip zero-width, Unicode Tag (`U+E0000–U+E007F`), and bidi control characters (preserving Japanese `U+3000`), offer optional `strip_urls`, and log tool calls to `security_events` without email content. OpenAI-compatible HTML translation uses strict indexed JSON objects (`{"0": ...}`) with tag/URL-count checks, and DeepL skips sensitive emails when `exclude_sensitive` is enabled.
- **Host / CSRF / Headers / Rate limiting:** `TrustedHostMiddleware` blocks DNS rebinding, `csrf_origin_guard` protects cookie-authenticated writes, UI responses set `X-Frame-Options: DENY`, `COOP: same-origin`, `CORP: same-origin`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, and strict CSP (`object-src 'none'`). API routes enforce sliding-window rate limiting and `Content-Length` + streaming body caps, and logging installs `SecretRedactingFilter`.

## Deployment Recommendations

- Always terminate **HTTPS** in front of Amayadori-messages for remote access (e.g., Tailscale, Caddy, Nginx, or Cloudflare Tunnel).
- Keep `AMAYADORI_MSG_ALLOW_SELF_REGISTRATION=false`. API docs are auto-disabled on non-loopback hosts or when `AMAYADORI_MSG_TRUSTED_PROXIES` is set; set `AMAYADORI_MSG_ENABLE_DOCS=false` explicitly for tunnels that don't use trusted proxies.
- Leave `AMAYADORI_MSG_DEV_MODE=false` in production (it allows the Vite dev server origins).
- Set `AMAYADORI_MSG_TRUSTED_PROXIES` only to the exact IP(s) of your reverse proxy.
- Never commit `.env`, `data/`, or any `*.db` / `*token*.json` / `*credentials*.json` files.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories (do not open a public issue containing exploit details or private data).
