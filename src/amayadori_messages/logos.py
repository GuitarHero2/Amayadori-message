"""Non-blocking live BIMI DNS resolver + optional favicon fallback with local disk & SQLite caching."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import httpx

from amayadori_messages.brands import extract_root_domain
from amayadori_messages.config import Settings
from amayadori_messages.db import Database

_MAX_LOGO_BYTES = 256 * 1024
_MAX_SVG_NODES = 1500
_MAX_SVG_DEPTH = 40
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_MISS_TTL_DAYS = 7
_DOMAIN_RE = re.compile(r"^[a-z0-9.-]{3,253}$", re.I)
_BIMI_KV_RE = re.compile(r"\b([a-z])\s*=\s*([^;\s]+)", re.I)
_CSS_URL_TARGET_RE = re.compile(r"url\s*\(\s*['\"]?([^'\")]+?)['\"]?\s*\)", re.I)
_ALLOWED_SVG_TAGS = {
    "svg", "g", "defs", "title", "desc", "metadata", "symbol", "use",
    "path", "circle", "ellipse", "rect", "line", "polyline", "polygon",
    "text", "tspan", "lineargradient", "radialgradient", "stop",
    "clippath", "mask", "pattern", "filter", "fegaussianblur", "feoffset",
    "feblend", "fecomposite", "fecolormatrix", "feflood", "femerge",
    "femergenode", "style", "switch", "solidcolor",
}


def _xml_local_name(tag_or_attr: str) -> str:
    if "}" in tag_or_attr:
        return tag_or_attr.rsplit("}", 1)[-1].lower()
    if ":" in tag_or_attr:
        return tag_or_attr.rsplit(":", 1)[-1].lower()
    return tag_or_attr.lower()


def _has_unsafe_css_url(text: str) -> bool:
    for m in _CSS_URL_TARGET_RE.finditer(text or ""):
        target = m.group(1).strip()
        if not target.startswith("#"):
            return True
    return False


def is_safe_svg(data: bytes) -> bool:
    """Parse SVG XML safely (blocking DTD/ENTITY, non-allowlisted tags, on* handlers, external refs, and deep/huge DOMs).

    Allows internal fragment references such as fill="url(#grad1)", clip-path="url(#clip)", and href="#shape".
    """
    if not data or len(data) > _MAX_LOGO_BYTES:
        return False
    low = data.lower()
    if b"<!doctype" in low or b"<!entity" in low:
        return False
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return False
    if _xml_local_name(root.tag) != "svg":
        return False
    stack: list[tuple[ET.Element, int]] = [(root, 1)]
    node_count = 0
    while stack:
        elem, depth = stack.pop()
        node_count += 1
        if node_count > _MAX_SVG_NODES or depth > _MAX_SVG_DEPTH:
            return False
        tag = _xml_local_name(elem.tag)
        if tag not in _ALLOWED_SVG_TAGS:
            return False
        if tag == "style" and elem.text:
            st_low = elem.text.lower()
            if "@import" in st_low or "javascript:" in st_low or "expression(" in st_low:
                return False
            if _has_unsafe_css_url(elem.text):
                return False
        for raw_attr, val in elem.attrib.items():
            attr = _xml_local_name(raw_attr)
            if attr.startswith("on"):
                return False
            sval = (val or "").strip()
            if attr == "href":
                if sval and not sval.startswith("#"):
                    return False
            elif _has_unsafe_css_url(sval):
                return False
            elif attr == "style" and any(bad in sval.lower() for bad in ("@import", "javascript:", "expression(")):
                return False
        for child in elem:
            stack.append((child, depth + 1))
    return True


@dataclass
class ResolvedLogo:
    domain: str
    content_type: str
    file_path: Path
    source: str  # "bimi" | "favicon"
    has_vmc: bool


def parse_bimi_txt(txt: str) -> tuple[str | None, bool]:
    """Parse a BIMI TXT record (e.g. 'v=BIMI1; l=https://.../logo.svg; a=https://.../cert.pem')."""
    cleaned = (txt or "").strip().strip('"').replace('" "', "")
    if "bimi1" not in cleaned.lower():
        return None, False
    fields = {m.group(1).lower(): m.group(2).strip() for m in _BIMI_KV_RE.finditer(cleaned)}
    if fields.get("v", "").upper() != "BIMI1":
        return None, False
    logo_url = fields.get("l") or ""
    if not logo_url.lower().startswith("https://"):
        return None, False
    has_vmc = bool((fields.get("a") or "").lower().startswith("https://"))
    return logo_url, has_vmc


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_forbidden_ip(ip_obj.ipv4_mapped)
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET:
        return True
    return False


def is_safe_public_https_url(url: str) -> bool:
    """Reject non-HTTPS URLs, non-443 ports, userinfo, and hosts resolving to private/reserved/mapped IPs (SSRF guard)."""
    try:
        parsed = urlparse(url)
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            return False
        if parsed.username or parsed.password:
            return False
        if parsed.port not in (None, 443):
            return False
        host = parsed.hostname.lower().strip("[]")
        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            return False
        # Direct IP literal check before DNS lookup
        try:
            literal = ipaddress.ip_address(host)
            if _is_forbidden_ip(literal):
                return False
        except ValueError:
            pass
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not infos:
            return False
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if _is_forbidden_ip(ip):
                return False
        return True
    except Exception:
        return False


def sniff_image_type(data: bytes, header_ctype: str = "") -> tuple[str, str] | None:
    """Return (content_type, file_ext) if payload is a valid SVG/PNG/JPEG/WebP/GIF/ICO image."""
    if not data or len(data) > _MAX_LOGO_BYTES:
        return None
    head = data[:512].lstrip()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif", ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon", ".ico"
    head_l = head.lower()
    if head_l.startswith(b"<svg") or (head_l.startswith(b"<?xml") and b"<svg" in data[:2048].lower()):
        if not is_safe_svg(data):
            return None
        return "image/svg+xml", ".svg"
    return None


class SenderLogoService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        *,
        on_logo_ready: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.logos_dir = settings.logos_dir
        self.logos_dir.mkdir(parents=True, exist_ok=True)
        self._on_logo_ready = on_logo_ready
        # Isolated tiny pool so outbound BIMI DNS/HTTP NEVER starves FastAPI's request threadpool.
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="logo-fetch")
        self._queued: set[str] = set()
        self._queue_lock = threading.Lock()
        self._recent_inflight: dict[str, float] = {}

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    # --- Settings persisted in SQLite meta (ON by default) ---

    def cache_locally_enabled(self) -> bool:
        with self.db.connection() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'logo_cache_locally'").fetchone()
            return True if row is None else (row["value"] == "1")

    def set_cache_locally(self, enabled: bool) -> bool:
        with self.db.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('logo_cache_locally', ?)",
                ("1" if enabled else "0",),
            )
        return enabled

    # --- Fast cache-only lookup (< 1 ms) ---

    def get_cached(self, raw_domain: str, *, allow_favicon: bool = False) -> tuple[ResolvedLogo | None, bool]:
        """Return (resolved_logo, is_definitive_miss). Never performs network I/O."""
        d = (raw_domain or "").strip().lower().strip(".")
        if not _DOMAIN_RE.match(d) or d == "localhost":
            return None, True
        root = extract_root_domain(d)
        if not root:
            return None, True

        now = datetime.now(timezone.utc)
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM sender_logos WHERE domain = ?", (root,)).fetchone()
            if not row:
                return None, False
            if row["status"] == "ok" and row["rel_path"]:
                p = (self.logos_dir / row["rel_path"]).resolve()
                if p.exists() and p.is_relative_to(self.logos_dir.resolve()):
                    if allow_favicon or row["source"] == "bimi":
                        return (
                            ResolvedLogo(
                                domain=root,
                                content_type=row["content_type"] or "application/octet-stream",
                                file_path=p,
                                source=row["source"],
                                has_vmc=bool(row["has_vmc"]),
                            ),
                            False,
                        )
                    return None, True
            elif row["status"] == "missing":
                fetched_dt = datetime.fromisoformat(row["fetched_at"])
                if not (allow_favicon and row["source"] == "bimi_miss"):
                    if now - fetched_dt < timedelta(days=_MISS_TTL_DAYS):
                        return None, True
        return None, False

    def enqueue_fetch(self, raw_domain: str, *, allow_favicon: bool = False) -> None:
        """Schedule a background DNS/HTTPS fetch without blocking any HTTP request."""
        if not self.cache_locally_enabled():
            return
        d = (raw_domain or "").strip().lower().strip(".")
        if not _DOMAIN_RE.match(d) or d == "localhost":
            return
        root = extract_root_domain(d)
        if not root:
            return
        with self._queue_lock:
            if root in self._queued or len(self._queued) > 200:
                return
            self._queued.add(root)

        def _job() -> None:
            try:
                res = self.resolve_domain(d, allow_favicon=allow_favicon)
                if res and self._on_logo_ready:
                    self._on_logo_ready({
                        "domain": res.domain,
                        "source": res.source,
                        "has_vmc": res.has_vmc,
                    })
            finally:
                with self._queue_lock:
                    self._queued.discard(root)

        self._executor.submit(_job)

    # --- Synchronous resolver (used by background worker & tests) ---

    def _query_bimi_dns(self, domain: str) -> tuple[str | None, bool]:
        try:
            resp = httpx.get(
                "https://dns.google/resolve",
                params={"name": f"default._bimi.{domain}", "type": "TXT"},
                timeout=3.5,
            )
            if resp.status_code != 200:
                return None, False
            answers = resp.json().get("Answer") or []
            for ans in answers:
                if ans.get("type") == 16 and ans.get("data"):
                    logo_url, has_vmc = parse_bimi_txt(str(ans["data"]))
                    if logo_url:
                        return logo_url, has_vmc
        except Exception:
            return None, False
        return None, False

    def _download_image(self, url: str) -> tuple[bytes, str, str] | None:
        current = url
        try:
            with httpx.Client(follow_redirects=False, timeout=4.5) as client:
                for _ in range(5):
                    if not is_safe_public_https_url(current):
                        return None
                    with client.stream(
                        "GET",
                        current,
                        headers={"User-Agent": "AmayadoriMessages/0.2 (local-logo-cache)"},
                    ) as resp:
                        if resp.status_code in {301, 302, 303, 307, 308}:
                            loc = resp.headers.get("location") or ""
                            if not loc:
                                return None
                            current = urljoin(current, loc)
                            continue
                        if resp.status_code != 200:
                            return None
                        chunks: list[bytes] = []
                        total = 0
                        for chunk in resp.iter_bytes():
                            total += len(chunk)
                            if total > _MAX_LOGO_BYTES:
                                return None
                            chunks.append(chunk)
                        data = b"".join(chunks)
                        sniffed = sniff_image_type(data, resp.headers.get("content-type", ""))
                        if not sniffed:
                            return None
                        return data, sniffed[0], sniffed[1]
            return None
        except Exception:
            return None

    def _save_blob(self, domain: str, data: bytes, ext: str) -> tuple[str, Path]:
        digest = hashlib.sha256(domain.encode("utf-8")).hexdigest()[:24]
        rel = f"{digest}{ext}"
        target = self.logos_dir / rel
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return rel, target

    def resolve_domain(self, raw_domain: str, *, allow_favicon: bool = False) -> ResolvedLogo | None:
        cached, miss = self.get_cached(raw_domain, allow_favicon=allow_favicon)
        if cached:
            return cached
        if miss:
            return None

        d = (raw_domain or "").strip().lower().strip(".")
        root = extract_root_domain(d)
        if not root:
            return None

        last_try = self._recent_inflight.get(root, 0.0)
        if time.monotonic() - last_try < 3.0:
            return None
        self._recent_inflight[root] = time.monotonic()

        now = datetime.now(timezone.utc)
        candidates = [d, root] if d != root else [root]
        for cand in candidates:
            logo_url, has_vmc = self._query_bimi_dns(cand)
            if logo_url:
                dl = self._download_image(logo_url)
                if dl:
                    data, ctype, ext = dl
                    rel, path = self._save_blob(root, data, ext)
                    with self.db.connection() as conn:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO sender_logos
                                (domain, status, source, has_vmc, content_type, rel_path, logo_url, byte_size, fetched_at)
                            VALUES (?, 'ok', 'bimi', ?, ?, ?, ?, ?, ?)
                            """,
                            (root, int(has_vmc), ctype, rel, logo_url, len(data), now.isoformat()),
                        )
                    return ResolvedLogo(domain=root, content_type=ctype, file_path=path, source="bimi", has_vmc=has_vmc)

        if allow_favicon:
            fav_url = f"https://www.google.com/s2/favicons?domain={quote(root)}&sz=128"
            dl = self._download_image(fav_url)
            if dl:
                data, ctype, ext = dl
                rel, path = self._save_blob(root, data, ext)
                with self.db.connection() as conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO sender_logos
                            (domain, status, source, has_vmc, content_type, rel_path, logo_url, byte_size, fetched_at)
                        VALUES (?, 'ok', 'favicon', 0, ?, ?, ?, ?, ?)
                        """,
                        (root, ctype, rel, fav_url, len(data), now.isoformat()),
                    )
                return ResolvedLogo(domain=root, content_type=ctype, file_path=path, source="favicon", has_vmc=False)

        miss_source = "full_miss" if allow_favicon else "bimi_miss"
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO sender_logos
                    (domain, status, source, has_vmc, content_type, rel_path, logo_url, byte_size, fetched_at)
                VALUES (?, 'missing', ?, 0, NULL, NULL, NULL, 0, ?)
                """,
                (root, miss_source, now.isoformat()),
            )
        return None

    def cached_sources(self) -> dict[str, dict[str, Any]]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT domain, source, has_vmc FROM sender_logos WHERE status = 'ok'"
            ).fetchall()
            return {
                r["domain"]: {"source": r["source"], "has_vmc": bool(r["has_vmc"])}
                for r in rows
            }

    def missing_domains(self) -> list[str]:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=_MISS_TTL_DAYS)).isoformat()
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT domain FROM sender_logos WHERE status = 'missing' AND source = 'full_miss' AND fetched_at >= ?",
                (cutoff,),
            ).fetchall()
            return [r["domain"] for r in rows]

    def stats(self) -> dict[str, Any]:
        with self.db.connection() as conn:
            bimi = conn.execute("SELECT COUNT(*) FROM sender_logos WHERE status = 'ok' AND source = 'bimi'").fetchone()[0]
            fav = conn.execute("SELECT COUNT(*) FROM sender_logos WHERE status = 'ok' AND source = 'favicon'").fetchone()[0]
            misses = conn.execute("SELECT COUNT(*) FROM sender_logos WHERE status = 'missing'").fetchone()[0]
            bytes_sum = conn.execute("SELECT COALESCE(SUM(byte_size), 0) FROM sender_logos WHERE status = 'ok'").fetchone()[0]
        return {
            "bimi_cached": int(bimi),
            "favicon_cached": int(fav),
            "misses_cached": int(misses),
            "total_bytes": int(bytes_sum or 0),
            "cache_locally": self.cache_locally_enabled(),
        }

    def clear_cache(self) -> dict[str, int]:
        removed = 0
        for p in list(self.logos_dir.iterdir()):
            if p.is_file():
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM sender_logos")
            db_rows = cur.rowcount
        return {"files_removed": removed, "rows_cleared": int(db_rows)}
