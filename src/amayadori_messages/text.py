"""Multilingual text folding, HTML->Markdown conversion, MIME parsing, and language hints."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

_INVISIBLE_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\u034f\ufeff\xa0\u2060]+")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_HTML_STUB_PHRASES = (
    "please use an email client supporting html email",
    "view this email in your browser",
    "your email client does not support html",
)
_REF_ID_RE = re.compile(r"<[^>]+>|\S+")
_JP_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")
_HIRAGANA_KATAKANA_RE = re.compile(r"[\u3040-\u30ff]")
_LATIN_WORD_RE = re.compile(r"[a-zA-Z\u00c0-\u017f]{2,}")
_ES_WORDS = {
    "hola", "gracias", "para", "como", "esta", "este", "tu", "tus", "con", "por",
    "que", "una", "uno", "del", "las", "los", "correo", "mensaje", "cuenta",
    "mañana", "también", "más", "pedido", "factura", "confirmación", "bienvenido",
}
_SV_WORDS = {
    "hej", "tack", "för", "och", "att", "det", "som", "har", "din", "ditt",
    "dina", "med", "inte", "till", "från", "eller", "den", "är", "på", "nu",
    "välkommen", "bekräftelse", "kvitto", "beställning", "faktura", "konto",
}
_EN_WORDS = {
    "the", "and", "your", "you", "for", "with", "that", "this", "from", "have",
    "will", "are", "please", "thank", "thanks", "hello", "dear", "order",
    "invoice", "receipt", "account", "message", "email", "welcome", "update",
}


def fold_text(text: str) -> str:
    """Fold text for accent-insensitive and case-insensitive multilingual search.

    Handles Spanish (á é í ó ú ñ), Swedish (å ä ö), Latin diacritics, and full-width
    compatibility normalization (NFKD) while keeping Japanese kana/kanji intact.
    """
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return _MULTI_SPACE_RE.sub(" ", stripped.casefold()).strip()


def clean_plain_text(raw: str) -> str:
    text = html_lib.unescape(raw or "")
    text = _INVISIBLE_CHARS_RE.sub(" ", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    compact = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", compact).strip()


class _HTMLToMarkdownParser(HTMLParser):
    _SKIP = {"script", "style", "head", "title", "noscript", "svg"}
    _BLOCK = {"p", "div", "section", "article", "header", "footer", "blockquote", "tr", "table"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []
        self._link_href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        if t == "br":
            self._append("\n")
        elif t in {"h1", "h2", "h3", "h4"}:
            level = int(t[1])
            self._append("\n\n" + ("#" * level) + " ")
        elif t == "li":
            self._append("\n- ")
        elif t == "hr":
            self._append("\n\n---\n\n")
        elif t == "blockquote":
            self._append("\n> ")
        elif t in self._BLOCK:
            self._append("\n")
        elif t in {"td", "th"}:
            self._append("  ")
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href.lower().startswith(("http://", "https://", "mailto:")):
                self._link_href = href
                self._link_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if t == "a" and self._link_href is not None:
            label = clean_plain_text("".join(self._link_text))
            href = self._link_href
            self._link_href = None
            self._link_text = []
            if label and label != href and len(href) < 300:
                self._parts.append(f"[{label}]({href})")
            elif label:
                self._parts.append(label)
        elif t in {"h1", "h2", "h3", "h4"}:
            self._append("\n\n")
        elif t in self._BLOCK:
            self._append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        self._append(data)

    def _append(self, text: str) -> None:
        if self._link_href is not None:
            self._link_text.append(text)
        else:
            self._parts.append(text)

    def get_markdown(self) -> str:
        joined = "".join(self._parts)
        return clean_plain_text(joined)


def html_to_markdown(raw_html: str) -> str:
    if not raw_html:
        return ""
    try:
        parser = _HTMLToMarkdownParser()
        parser.feed(raw_html)
        parser.close()
        return parser.get_markdown()
    except Exception:
        return clean_plain_text(re.sub(r"<[^>]+>", " ", raw_html))


def detect_language(text: str) -> str:
    """Lightweight heuristic targeting Japanese, Spanish, Swedish, and English."""
    sample = (text or "")[:3000]
    if not sample.strip():
        return "unknown"

    jp_chars = len(_JP_CHAR_RE.findall(sample))
    kana_chars = len(_HIRAGANA_KATAKANA_RE.findall(sample))
    if kana_chars >= 3 or (jp_chars >= 6 and jp_chars / max(len(sample), 1) > 0.08):
        return "ja"

    words = [w.casefold() for w in _LATIN_WORD_RE.findall(sample)]
    if not words:
        return "unknown"

    es_score = sum(2 if w in {"ñ", "mañana", "también", "confirmación"} else 1 for w in words if w in _ES_WORDS)
    sv_score = sum(2 if any(ch in w for ch in "åäö") else 1 for w in words if w in _SV_WORDS)
    en_score = sum(1 for w in words if w in _EN_WORDS)

    if any(ch in sample.lower() for ch in ("¿", "¡", "ñ")):
        es_score += 2
    if any(ch in sample.lower() for ch in ("å", "ä", "ö")):
        sv_score += 2

    best_lang, best_score = max(
        (("es", es_score), ("sv", sv_score), ("en", en_score)),
        key=lambda pair: pair[1],
    )
    return best_lang if best_score >= 2 else "unknown"


def make_snippet(text: str, max_len: int = 200) -> str:
    unescaped = html_lib.unescape(text or "")
    flat = re.sub(r"\s+", " ", unescaped.replace("\n", " ")).strip()
    # Strip markdown link URLs from compact previews
    flat = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", flat)
    if len(flat) <= max_len:
        return flat
    return flat[: max_len - 1].rstrip() + "…"


@dataclass
class ParsedAttachment:
    filename: str
    content_type: str
    data: bytes
    content_id: str | None = None
    is_inline: bool = False


@dataclass
class ParsedEmail:
    rfc_message_id: str | None
    in_reply_to: str | None
    references: list[str]
    subject: str
    from_name: str
    from_email: str
    sender_display: str
    to_addrs: list[dict[str, str]]
    cc_addrs: list[dict[str, str]]
    date_utc: str
    date_ts: int
    plain_body: str
    markdown_body: str
    html_body: str
    snippet: str
    language: str
    content_sha256: str
    attachments: list[ParsedAttachment] = field(default_factory=list)


def _format_addresses(header_values: list[Any]) -> list[dict[str, str]]:
    raw_list = [str(v) for v in header_values if v]
    if not raw_list:
        return []
    result: list[dict[str, str]] = []
    for name, addr in getaddresses(raw_list):
        name_clean = clean_plain_text(name)
        addr_clean = (addr or "").strip().lower()
        if name_clean or addr_clean:
            result.append({"name": name_clean, "email": addr_clean})
    return result


def _parse_date(date_header: str | None, fallback_internal_ms: int | None = None) -> tuple[str, int]:
    if date_header:
        try:
            dt = parsedate_to_datetime(date_header)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_utc = dt.astimezone(timezone.utc)
            return dt_utc.isoformat(), int(dt_utc.timestamp())
        except Exception:
            pass
    if fallback_internal_ms is not None:
        dt_utc = datetime.fromtimestamp(fallback_internal_ms / 1000.0, tz=timezone.utc)
        return dt_utc.isoformat(), int(dt_utc.timestamp())
    now = datetime.now(timezone.utc)
    return now.isoformat(), int(now.timestamp())


_MAX_MIME_PARTS = 250
_MAX_MIME_DEPTH = 12
_MAX_PART_BYTES = 32 * 1024 * 1024


def _iter_mime_leaves(root_msg: EmailMessage):
    """Walk MIME leaves with strict part-count and nesting-depth bounds."""
    stack: list[tuple[Any, int]] = [(root_msg, 0)]
    seen = 0
    while stack:
        node, depth = stack.pop()
        if depth > _MAX_MIME_DEPTH:
            continue
        if node.is_multipart():
            try:
                children = node.get_payload()
            except Exception:
                continue
            if isinstance(children, list):
                for child in reversed(children):
                    stack.append((child, depth + 1))
        else:
            seen += 1
            if seen > _MAX_MIME_PARTS:
                break
            yield node


def parse_raw_email(
    raw_bytes: bytes,
    *,
    snippet_hint: str = "",
    internal_date_ms: int | None = None,
) -> ParsedEmail:
    """Parse RFC 5322 bytes into structured text, Markdown, HTML, metadata, and attachments."""
    msg = message_from_bytes(raw_bytes, policy=policy.default)
    assert isinstance(msg, EmailMessage)

    rfc_message_id = (msg.get("Message-ID") or "").strip() or None
    in_reply_to = (msg.get("In-Reply-To") or "").strip() or None
    refs_header = str(msg.get("References") or "")
    references = [r.strip() for r in _REF_ID_RE.findall(refs_header) if r.strip()]

    subject = clean_plain_text(str(msg.get("Subject") or "")) or "(no subject)"
    from_list = _format_addresses(msg.get_all("From", []))
    from_name = from_list[0]["name"] if from_list else ""
    from_email = from_list[0]["email"] if from_list else ""
    sender_display = f"{from_name} <{from_email}>" if from_name and from_email else (from_email or from_name or "unknown")

    to_addrs = _format_addresses(msg.get_all("To", []))
    cc_addrs = _format_addresses(msg.get_all("Cc", []))
    date_utc, date_ts = _parse_date(str(msg.get("Date") or "") or None, internal_date_ms)

    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[ParsedAttachment] = []

    if msg.is_multipart():
        for part in _iter_mime_leaves(msg):
            ctype = (part.get_content_type() or "application/octet-stream").lower()
            disposition = (part.get_content_disposition() or "").lower()
            filename = part.get_filename()
            cid_raw = part.get("Content-ID")
            cid = str(cid_raw).strip().strip("<>") if cid_raw else None

            try:
                payload = part.get_payload(decode=True)
            except Exception:
                payload = None
            if payload is None or len(payload) > _MAX_PART_BYTES:
                continue

            is_explicit_attachment = disposition == "attachment" or (disposition == "inline" and (filename or cid))
            if is_explicit_attachment or (ctype not in {"text/plain", "text/html"} and (filename or cid or ctype.startswith("image/") or ctype.startswith("application/"))):
                safe_name = clean_plain_text(filename or "") or (f"inline-{cid}" if cid else "attachment.bin")
                attachments.append(
                    ParsedAttachment(
                        filename=safe_name,
                        content_type=ctype,
                        data=payload,
                        content_id=cid,
                        is_inline=(disposition == "inline" or (bool(cid) and disposition != "attachment")),
                    )
                )
                continue

            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")

            if ctype == "text/plain" and text.strip():
                plain_parts.append(text)
            elif ctype == "text/html" and text.strip():
                html_parts.append(text)
    else:
        ctype = (msg.get_content_type() or "text/plain").lower()
        payload = msg.get_payload(decode=True) or b""
        charset = msg.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")
        if ctype == "text/html":
            html_parts.append(text)
        else:
            plain_parts.append(text)

    plain_joined = clean_plain_text("\n\n".join(plain_parts))
    html_joined = "\n\n".join(html_parts)
    markdown_from_html = html_to_markdown(html_joined) if html_joined else ""

    plain_lower = plain_joined.casefold()
    plain_is_stub = (
        not plain_joined
        or (len(plain_joined) < 400 and any(p in plain_lower for p in _HTML_STUB_PHRASES))
    )
    if plain_is_stub and markdown_from_html:
        plain_body = markdown_from_html
        markdown_body = markdown_from_html
    else:
        plain_body = plain_joined or clean_plain_text(snippet_hint)
        markdown_body = markdown_from_html if (markdown_from_html and len(markdown_from_html) > len(plain_joined) * 0.6 and not plain_joined) else plain_body

    snippet = make_snippet(snippet_hint or plain_body or markdown_body)
    lang = detect_language(f"{subject}\n{plain_body[:2000]}")

    dedup_basis = "\n".join([
        rfc_message_id or "",
        subject,
        from_email,
        str(date_ts),
        plain_body[:512],
    ]).encode("utf-8", errors="replace")
    content_sha256 = hashlib.sha256(dedup_basis).hexdigest()

    return ParsedEmail(
        rfc_message_id=rfc_message_id,
        in_reply_to=in_reply_to,
        references=references,
        subject=subject,
        from_name=from_name,
        from_email=from_email,
        sender_display=sender_display,
        to_addrs=to_addrs,
        cc_addrs=cc_addrs,
        date_utc=date_utc,
        date_ts=date_ts,
        plain_body=plain_body,
        markdown_body=markdown_body,
        html_body=html_joined,
        snippet=snippet,
        language=lang,
        content_sha256=content_sha256,
        attachments=attachments,
    )
