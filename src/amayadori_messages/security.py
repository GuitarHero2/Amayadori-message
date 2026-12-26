"""Security helpers: API key hashing, Windows DPAPI secret encryption, and HTML sanitization."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hashlib
import hmac
import html as html_lib
import logging
import os
import re
import secrets
import struct
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlparse

_DPAPI_MAGIC = b"AMDPAPI1\n"
_ENC_MAGIC = b"AMENC1\n"
_SECRET_REDACT_RE = re.compile(
    r"("
    r"Bearer\s+[A-Za-z0-9._\-]+"
    r"|DeepL-Auth-Key\s+[A-Za-z0-9._:\-]+"
    r"|am_(?:sess_)?[A-Za-z0-9._\-]{12,}"
    r"|sk-[A-Za-z0-9._\-]{12,}"
    r"|(?:authorization|cookie|x-api-key)\s*[:=]\s*[^\s,;\"']+"
    r"|(?:access_token|refresh_token|client_secret|id_token|code|token)=[^&\s\"']+"
    r")",
    re.I,
)
_BIDI_AND_CTRL_RE = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
DANGEROUS_ATTACHMENT_EXTENSIONS = (
    ".html", ".htm", ".svg", ".xml", ".xhtml", ".js", ".jse", ".vbs", ".vbe",
    ".wsf", ".hta", ".lnk", ".ps1", ".bat", ".cmd", ".exe", ".msi", ".scr",
    ".com", ".pif", ".iso", ".img", ".jar", ".docm", ".xlsm", ".pptm",
)
_DOMAIN_IN_LINK_TEXT_RE = re.compile(r"\b([a-z0-9-]+(?:\.[a-z0-9-]+)+)\b", re.I)

_ALLOWED_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col", "colgroup",
    "dd", "del", "details", "div", "dl", "dt", "em", "figcaption", "figure", "font",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "ins", "kbd", "li",
    "mark", "ol", "p", "pre", "q", "s", "small", "span", "strong", "sub",
    "summary", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr",
    "u", "ul",
}
_VOID_TAGS = {"br", "col", "hr", "img"}
_DROP_CONTENT_TAGS = {
    "script", "head", "title", "noscript", "iframe", "frame",
    "frameset", "object", "embed", "applet", "svg", "math", "form", "template",
}
_SAFE_URL_SCHEMES = {"http", "https", "mailto", "tel"}
_SAFE_STYLE_PROPS = {
    "align-items", "background", "background-color", "background-image",
    "border", "border-bottom", "border-collapse", "border-color",
    "border-left", "border-radius", "border-right", "border-spacing",
    "border-style", "border-top", "border-width", "box-sizing", "color",
    "display", "flex", "flex-direction", "flex-wrap", "font", "font-family",
    "font-size", "font-style", "font-variant", "font-weight", "gap", "height",
    "justify-content", "letter-spacing", "line-height", "list-style",
    "list-style-type", "margin", "margin-bottom", "margin-left",
    "margin-right", "margin-top", "max-height", "max-width", "min-height",
    "min-width", "object-fit", "opacity", "overflow", "overflow-x",
    "padding", "padding-bottom", "padding-left", "padding-right",
    "padding-top", "table-layout", "text-align", "text-decoration",
    "text-indent", "text-transform", "vertical-align", "white-space",
    "width", "word-break", "word-wrap",
}
_DANGEROUS_CSS_RE = re.compile(r"(expression\s*\(|@import|behavior\s*:|javascript:|vbscript:|-moz-binding)", re.I)
_CSS_URL_RE = re.compile(r"url\s*\([^)]*\)", re.I)
_REMOTE_IMG_RE = re.compile(r"""<img\b[^>]*\bsrc\s*=\s*["']?https?://""", re.I)


def has_remote_images(raw_html: str) -> bool:
    return bool(raw_html and _REMOTE_IMG_RE.search(raw_html))


def _sanitize_stylesheet(css: str, allow_remote_images: bool) -> str:
    if not css:
        return ""
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    cleaned = re.sub(r"</\s*style", "", cleaned, flags=re.I)
    cleaned = re.sub(r"@import[^;]*;?", "", cleaned, flags=re.I)
    cleaned = _DANGEROUS_CSS_RE.sub("", cleaned)
    if not allow_remote_images:
        cleaned = _CSS_URL_RE.sub("none", cleaned)
    else:
        # Block non-http/data url() schemes inside stylesheets
        def _keep_safe_url(m: re.Match[str]) -> str:
            inner = m.group(0)
            if re.search(r"url\s*\(\s*['\"]?\s*(https?://|data:image/(png|jpeg|jpg|gif|webp))", inner, re.I):
                return inner
            return "none"
        cleaned = _CSS_URL_RE.sub(_keep_safe_url, cleaned)
    return cleaned.strip()[:120000]


def generate_api_key() -> tuple[str, str, str]:
    """Return (plaintext_key, prefix, sha256_hex_hash)."""
    raw = "am_" + secrets.token_urlsafe(32)
    return raw, raw[:10], hash_api_key(raw)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


# --- Password hashing (stdlib scrypt, zero native deps) & session tokens ---

def hash_password(password: str) -> str:
    n, r, p = 16384, 8, 1
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode('ascii')}${base64.b64encode(dk).decode('ascii')}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, n_s, r_s, p_s, salt_b64, hash_b64 = (stored_hash or "").split("$", 5)
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def generate_session_token() -> tuple[str, str]:
    """Return (raw_session_token, sha256_hex_hash)."""
    raw = "am_sess_" + secrets.token_urlsafe(32)
    return raw, hash_api_key(raw)


def redact_secrets(text: str) -> str:
    """Redact API keys, session tokens, Bearer/Cookie headers, and OAuth params from logs/errors."""
    return _SECRET_REDACT_RE.sub("[REDACTED]", text or "")


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs credentials and OAuth query params from emitted log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        redacted = redact_secrets(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def sanitize_download_filename(filename: str) -> str:
    """Sanitize attachment filenames against path traversal, bidi spoofing, and Windows reserved names."""
    raw = (filename or "attachment.bin").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]
    base = _BIDI_AND_CTRL_RE.sub("", base)
    base = base.replace('"', "").replace("'", "")
    base = re.sub(r'[<>:|?*]', "_", base)
    base = re.sub(r"\s+", " ", base).strip().rstrip(". ")
    if not base or base in {".", ".."}:
        return "attachment.bin"
    stem, dot, ext = base.rpartition(".")
    check_stem = (stem if dot else base).upper().rstrip(". ")
    if check_stem in _WINDOWS_RESERVED_NAMES:
        base = f"_{base}"
    if len(base) > 180:
        if dot and len(ext) <= 16:
            base = base[: 179 - len(ext)] + "." + ext
        else:
            base = base[:180]
    return base


def is_dangerous_attachment(filename: str) -> bool:
    return (filename or "").strip().lower().rstrip(". ").endswith(DANGEROUS_ATTACHMENT_EXTENSIONS)


def warn_if_windows_admin(logger: logging.Logger) -> bool:
    """Warn on startup when running elevated on Windows; returns True if elevated."""
    if sys.platform != "win32":
        return False
    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
    if is_admin:
        logger.warning(
            "Running Amayadori-messages with Administrator privileges on Windows. "
            "Prefer running under a normal user account to reduce local blast radius."
        )
    return is_admin


def apply_windows_data_acl(data_dir: Path, logger: logging.Logger, *, enforce: bool = False) -> None:
    """Optionally restrict NTFS ACLs on data_dir to the current user (never touches permissions unless enforce=True)."""
    if sys.platform != "win32" or not data_dir.exists():
        return
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    principal = f"{domain}\\{user}" if (domain and user) else user
    if not principal:
        return
    if not enforce:
        return
    try:
        res = subprocess.run(
            ["icacls", str(data_dir), "/inheritance:r", "/grant:r", f"{principal}:(OI)(CI)F"],
            capture_output=True,
            text=True,
            timeout=15.0,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if res.returncode == 0:
            logger.info("Restricted NTFS ACLs on %s to %s", data_dir, principal)
        else:
            logger.warning("Could not restrict NTFS ACLs on %s: %s", data_dir, (res.stderr or res.stdout).strip())
    except Exception as exc:
        logger.warning("Skipping NTFS ACL restriction on %s: %s", data_dir, exc)


# --- Optional RFC 6238 TOTP 2FA (pure stdlib, zero extra dependencies) ---

def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def build_totp_uri(secret: str, username: str, issuer: str = "Amayadori-messages") -> str:
    label = quote(f"{issuer}:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


def _totp_at(secret: str, counter: int, digits: int = 6) -> str:
    padded = secret.upper().replace(" ", "")
    padded += "=" * (-len(padded) % 8)
    key = base64.b32decode(padded, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def verify_totp_code(secret: str, code: str, *, window: int = 1, now_ts: int | None = None) -> bool:
    clean = re.sub(r"\s+", "", code or "")
    if not clean.isdigit() or len(clean) != 6 or not secret:
        return False
    step = int((time.time() if now_ts is None else now_ts) // 30)
    try:
        for delta in range(-window, window + 1):
            if hmac.compare_digest(_totp_at(secret, step + delta), clean):
                return True
    except Exception:
        return False
    return False


def generate_recovery_codes(count: int = 8) -> tuple[list[str], list[str]]:
    """Return (plaintext_codes, sha256_hashes)."""
    plain: list[str] = []
    hashes: list[str] = []
    for _ in range(count):
        raw = secrets.token_hex(5).upper()
        formatted = f"{raw[:5]}-{raw[5:]}"
        plain.append(formatted)
        hashes.append(hash_api_key(formatted))
    return plain, hashes


# --- Cross-platform AES-256-GCM secret encryption (AMENC1) ---

def _aes_encrypt(data: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    ct = AESGCM(key).encrypt(nonce, data, None)
    return _ENC_MAGIC + salt + nonce + ct


def _aes_decrypt(payload: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not passphrase:
        raise ValueError("AMAYADORI_MSG_SECRETS_KEY is required to decrypt AMENC1 secrets.")
    body = payload[len(_ENC_MAGIC) :]
    salt, nonce, ct = body[:16], body[16:28], body[28:]
    key = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return AESGCM(key).decrypt(nonce, ct, None)


def protect_secret_bytes(raw: bytes, *, backend: str = "dpapi", secrets_key: str = "") -> bytes:
    if secrets_key and backend in {"key", "aes"}:
        return _aes_encrypt(raw, secrets_key)
    if backend == "dpapi" and sys.platform == "win32":
        return _DPAPI_MAGIC + _dpapi_protect(raw)
    if secrets_key:
        return _aes_encrypt(raw, secrets_key)
    return raw


def unprotect_secret_bytes(payload: bytes, *, secrets_key: str = "") -> bytes:
    if payload.startswith(_DPAPI_MAGIC):
        return _dpapi_unprotect(payload[len(_DPAPI_MAGIC) :])
    if payload.startswith(_ENC_MAGIC):
        return _aes_decrypt(payload, secrets_key)
    return payload


def protect_secret_text(text: str, *, backend: str = "dpapi", secrets_key: str = "") -> str:
    raw = text.encode("utf-8")
    protected = protect_secret_bytes(raw, backend=backend, secrets_key=secrets_key)
    if protected is raw:
        return text
    return "enc:" + base64.b64encode(protected).decode("ascii")


def unprotect_secret_text(stored: str, *, secrets_key: str = "") -> str:
    if stored.startswith("enc:"):
        raw = base64.b64decode(stored[4:])
        return unprotect_secret_bytes(raw, secrets_key=secrets_key).decode("utf-8")
    return stored


# --- Secret storage (Windows DPAPI with safe plaintext fallback) ---

if sys.platform == "win32":
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = ctypes.wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(ctypes.wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = ctypes.wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]

    def _dpapi_protect(data: bytes) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DATA_BLOB(len(data), buf)
        blob_out = _DATA_BLOB()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "AmayadoriMessagesSecret",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(blob_out),
        )
        if not ok:
            raise OSError("Windows DPAPI CryptProtectData failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

    def _dpapi_unprotect(data: bytes) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DATA_BLOB(len(data), buf)
        blob_out = _DATA_BLOB()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(blob_out),
        )
        if not ok:
            raise OSError("Windows DPAPI CryptUnprotectData failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)
else:
    def _dpapi_protect(data: bytes) -> bytes:
        raise RuntimeError("DPAPI is only available on Windows")

    def _dpapi_unprotect(data: bytes) -> bytes:
        raise RuntimeError("DPAPI is only available on Windows")


def write_secret_file(path: Path, text: str, backend: str = "dpapi", secrets_key: str = "") -> None:
    """Persist secret text atomically, encrypting via DPAPI (Windows) or AES-256-GCM (when secrets_key is set)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = text.encode("utf-8")
    payload = protect_secret_bytes(raw, backend=backend, secrets_key=secrets_key)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(payload)
    if sys.platform != "win32":
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    tmp.replace(path)


def read_secret_file(path: Path, secrets_key: str = "") -> str:
    """Read a secret file encrypted with DPAPI, AES-256-GCM (AMENC1), or UTF-8 plaintext."""
    raw = path.read_bytes()
    return unprotect_secret_bytes(raw, secrets_key=secrets_key).decode("utf-8")


# --- Safe allowlist HTML sanitizer for sandboxed email preview ---

def _sanitize_style(style: str, allow_remote_images: bool = False) -> str:
    if not style or _DANGEROUS_CSS_RE.search(style):
        return ""
    kept: list[str] = []
    for part in style.split(";"):
        if ":" not in part:
            continue
        prop, value = part.split(":", 1)
        prop_clean = prop.strip().lower()
        value_clean = value.strip()
        if not value_clean or len(value_clean) >= 240:
            continue
        if "url(" in value_clean.lower():
            if not allow_remote_images:
                continue
            if not re.search(r"url\s*\(\s*['\"]?\s*(https?://|data:image/(png|jpeg|jpg|gif|webp))", value_clean, re.I):
                continue
        if prop_clean in _SAFE_STYLE_PROPS:
            kept.append(f"{prop_clean}: {value_clean}")
    return "; ".join(kept)


def _sanitize_url(url: str, *, allow_data_image: bool = False) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    if u.startswith("#"):
        return u
    if allow_data_image and u.lower().startswith("data:image/"):
        # Only allow common raster image MIME types, never SVG
        header = u.split(",", 1)[0].lower()
        if any(t in header for t in ("image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp")):
            return u
        return ""
    parsed = urlparse(u)
    if parsed.scheme.lower() in _SAFE_URL_SCHEMES:
        return u
    return ""


def _link_root_domain(host: str) -> str:
    parts = [p for p in (host or "").lower().strip(".").split(".") if p]
    if len(parts) >= 3 and parts[-2] in {"co", "com", "ne", "or", "ac", "go", "gov", "org"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host.lower().strip(".")


class _SafeHTMLSanitizer(HTMLParser):
    def __init__(
        self,
        message_id: str,
        allow_remote_images: bool,
        cid_resolver: dict[str, str] | None = None,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.message_id = message_id
        self.allow_remote_images = allow_remote_images
        self.cid_resolver = cid_resolver or {}
        self._drop_stack: list[str] = []
        self._in_style = False
        self._style_chunks: list[str] = []
        self._collected_css: list[str] = []
        self._out: list[str] = []
        self._link_stack: list[tuple[str, list[str]]] = []
        self.blocked_remote_images = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "style":
            self._in_style = True
            self._style_chunks = []
            return
        if t in _DROP_CONTENT_TAGS:
            self._drop_stack.append(t)
            return
        if self._drop_stack or t not in _ALLOWED_TAGS:
            return

        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        clean_attrs: list[str] = []

        style = _sanitize_style(attr_map.get("style", ""), allow_remote_images=self.allow_remote_images)
        if style:
            clean_attrs.append(f'style="{html_lib.escape(style, quote=True)}"')

        if t == "a":
            href = _sanitize_url(attr_map.get("href", ""))
            if href:
                clean_attrs.append(f'href="{html_lib.escape(href, quote=True)}"')
                clean_attrs.append('target="_blank"')
                clean_attrs.append('rel="noopener noreferrer nofollow"')
                host = (urlparse(href).hostname or "").lower()
                if "xn--" in host:
                    clean_attrs.append('data-risk="punycode"')
                    clean_attrs.append(f'title="{html_lib.escape(f"Warning: IDN/punycode domain ({host})", quote=True)}"')
                self._link_stack.append((host, []))
            else:
                self._link_stack.append(("", []))
        elif t == "img":
            src = attr_map.get("src", "").strip()
            resolved = ""
            if src.lower().startswith("cid:"):
                cid = src[4:].strip().strip("<>")
                resolved = self.cid_resolver.get(cid, "")
            elif src.lower().startswith("data:image/"):
                resolved = _sanitize_url(src, allow_data_image=True)
            elif src.lower().startswith(("http://", "https://")):
                if self.allow_remote_images:
                    resolved = _sanitize_url(src)
                else:
                    self.blocked_remote_images += 1
                    resolved = ""
            if not resolved:
                return
            clean_attrs.append(f'src="{html_lib.escape(resolved, quote=True)}"')
            alt = attr_map.get("alt", "")
            if alt:
                clean_attrs.append(f'alt="{html_lib.escape(alt, quote=True)}"')
            for dim in ("width", "height"):
                val = attr_map.get(dim, "").strip()
                if val.isdigit() and int(val) <= 2400:
                    clean_attrs.append(f'{dim}="{val}"')
        elif t == "font":
            for key in ("color", "face", "size"):
                val = attr_map.get(key, "").strip()
                if val and len(val) < 64 and re.match(r"^[a-zA-Z0-9#(),.\s'\"-]+$", val):
                    clean_attrs.append(f'{key}="{html_lib.escape(val, quote=True)}"')
        elif t in {"td", "th", "div", "p"}:
            for key in ("colspan", "rowspan", "align", "valign", "bgcolor", "width", "height"):
                val = attr_map.get(key, "").strip()
                if val and len(val) < 32 and re.match(r"^[a-zA-Z0-9#(),.\s%-]+$", val):
                    clean_attrs.append(f'{key}="{html_lib.escape(val, quote=True)}"')
        elif t == "table":
            for key in ("cellpadding", "cellspacing", "border", "width", "align", "bgcolor"):
                val = attr_map.get(key, "").strip()
                if val and len(val) < 32 and re.match(r"^[a-zA-Z0-9#(),.\s%-]+$", val):
                    clean_attrs.append(f'{key}="{html_lib.escape(val, quote=True)}"')

        attr_str = (" " + " ".join(clean_attrs)) if clean_attrs else ""
        self._out.append(f"<{t}{attr_str}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "style" and self._in_style:
            self._in_style = False
            safe_css = _sanitize_stylesheet("".join(self._style_chunks), self.allow_remote_images)
            if safe_css:
                self._collected_css.append(safe_css)
            self._style_chunks = []
            return
        if self._drop_stack:
            if t == self._drop_stack[-1]:
                self._drop_stack.pop()
            elif t in self._drop_stack:
                while self._drop_stack and self._drop_stack[-1] != t:
                    self._drop_stack.pop()
                if self._drop_stack:
                    self._drop_stack.pop()
            return
        if t in _ALLOWED_TAGS and t not in _VOID_TAGS:
            self._out.append(f"</{t}>")
            if t == "a" and self._link_stack:
                href_host, text_chunks = self._link_stack.pop()
                if href_host:
                    text_joined = "".join(text_chunks).strip()
                    warn = ""
                    if "xn--" in href_host:
                        warn = f"⚠ IDN: {href_host}"
                    else:
                        dm = _DOMAIN_IN_LINK_TEXT_RE.search(text_joined)
                        if dm:
                            shown_root = _link_root_domain(dm.group(1))
                            real_root = _link_root_domain(href_host)
                            if (
                                shown_root
                                and real_root
                                and shown_root != real_root
                                and "." in shown_root
                                and not shown_root.endswith((".jpg", ".png", ".gif", ".pdf", ".zip", ".svg"))
                                and not (shown_root.split(".")[0] in real_root and real_root.endswith("." + shown_root.split(".")[-1]))
                            ):
                                warn = f"⚠ {real_root}"
                    if warn:
                        self._out.append(
                            f'<span style="display:inline-block;margin-left:4px;padding:0 5px;border-radius:4px;'
                            f'background:#ffe4ec;color:#9b1c40;font-size:11px;font-weight:600;">{html_lib.escape(warn)}</span>'
                        )

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._style_chunks.append(data)
            return
        if not self._drop_stack:
            if self._link_stack:
                self._link_stack[-1][1].append(data)
            self._out.append(html_lib.escape(data))

    def get_result(self) -> tuple[str, int, str]:
        return "".join(self._out), self.blocked_remote_images, "\n".join(self._collected_css)


def sanitize_email_html(
    raw_html: str,
    message_id: str,
    allow_remote_images: bool = False,
    cid_resolver: dict[str, str] | None = None,
) -> tuple[str, int, str]:
    """Return (sanitized_body_html, blocked_remote_image_count, sanitized_css)."""
    parser = _SafeHTMLSanitizer(
        message_id=message_id,
        allow_remote_images=allow_remote_images,
        cid_resolver=cid_resolver,
    )
    parser.feed(raw_html or "")
    parser.close()
    return parser.get_result()
