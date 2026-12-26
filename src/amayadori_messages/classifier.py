"""Local 6-folder email classifier (All Mail, Inbox, Starred, Important, Purchases, Spam).

Implements conservative, transparent heuristics:
- Spam is isolated and requires combined evidence (never isolated spf=fail alone).
- Starred is strictly manual (plus Gmail STARRED label on initial import).
- Important uses a transparent integer score (threshold >= 3); Purchases alone adds 0 points.
- Purchases uses a 3-layer cascade: Schema.org structured data -> combined intent+anchor signals -> anti-promo filter.
"""

from __future__ import annotations

import email
import email.policy
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

_FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.jp", "hotmail.com",
    "outlook.com", "live.com", "icloud.com", "me.com", "aol.com", "proton.me",
    "protonmail.com", "yandex.com", "mail.ru", "gmx.com", "qq.com", "163.com",
}

_BRAND_KEYWORDS = {
    "paypal", "apple", "google", "microsoft", "amazon", "netflix", "chase",
    "amex", "visa", "stripe", "revolut", "wise", "klarna", "bank", "rakuten",
    "mizuho", "smbc", "dhl", "ups", "fedex", "postnord", "irs", "skatteverket",
}

_DANGEROUS_EXTENSIONS = (
    ".exe", ".scr", ".bat", ".cmd", ".com", ".pif", ".js", ".jse", ".vbs",
    ".vbe", ".wsf", ".iso", ".img", ".hta", ".docm", ".xlsm", ".pptm", ".jar",
)

_URL_SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "rb.gy", "is.gd", "shorturl.at",
    "cutt.ly", "ow.ly", "tiny.cc", "goo.gl", "rebrand.ly",
}

_AUTO_LOCAL_PARTS = {
    "noreply", "no-reply", "donotreply", "do-not-reply",
    "newsletter", "news", "marketing", "promo", "promotions", "offers",
}

_CRITICAL_ALERT_RE = re.compile(
    r"("
    r"\b2fa\b|two[- ]factor|verification code|security code|one[- ]time password|\botp\b|"
    r"new sign[- ]in|sign[- ]in attempt|password reset|reset your password|"
    r"payment failed|card declined|flight change|suspicious activity|account suspended|"
    r"c[oó]digo de verificaci[oó]n|inicio de sesi[oó]n|restablecer contrase[nñ]a|"
    r"pago rechazado|actividad sospechosa|cambio de vuelo|"
    r"verifieringskod|s[aä]kerhetskod|[aå]terst[aä]lla l[oö]senord|misslyckad betalning|"
    r"認証コード|確認コード|二段階認証|新しいログイン|パスワードリセット|パスワード再設定|支払い失敗|決済エラー|不正利用"
    r")",
    re.I,
)

_URGENT_PHISHING_RE = re.compile(
    r"("
    r"verify your account immediately|account will be (?:closed|suspended|locked)|"
    r"confirm your (?:password|card|bank)|urgent action required|enter your credentials|"
    r"verifica tu cuenta inmediatamente|tu cuenta ser[aá] suspendida|confirma tu contrase[nñ]a|"
    r"アカウントが停止|今すぐ確認|本人確認が必要|パスワードを入力"
    r")",
    re.I,
)

_SCHEMA_PURCHASE_RE = re.compile(
    r"schema\.org['\"/]?\s*(?:Order|Invoice|ParcelDelivery|FlightReservation|HotelReservation|EventReservation)\b|"
    r'["\']@type["\']\s*:\s*["\'](?:Order|Invoice|ParcelDelivery|FlightReservation|HotelReservation|EventReservation)["\']',
    re.I,
)

_PURCHASE_INTENT_RE = re.compile(
    r"("
    r"\b(?:order confirmation|your order|order placed|order summary|receipt|invoice|"
    r"payment received|thank you for your purchase|thanks for your order|purchase confirmation|"
    r"has shipped|shipped|out for delivery|delivered|tracking number|refund issued|refund|"
    r"subscription renewed|billing statement)\b|"
    r"\b(?:pedido|confirmaci[oó]n de pedido|tu pedido|compra realizada|tu compra|orden|"
    r"factura|recibo|comprobante|pago recibido|cargo realizado|enviado|en camino|entregado|reembolso)\b|"
    r"\b(?:best[aä]llning|orderbekr[aä]ftelse|kvitto|faktura|levererad|skickad|[aå]terbetalning)\b|"
    r"(?:ご注文|注文確認|注文内容|ご購入ありがとう|領収書|請求書|支払い完了|決済完了|発送のお知らせ|発送完了|お届け予定|配達完了|返金)"
    r")",
    re.I,
)

_CURRENCY_AMOUNT_RE = re.compile(
    r"(?:(\$|€|£|¥|USD|EUR|GBP|SEK|JPY|MXN|ARS|CLP|COP)\s?\d[\d.,]*|"
    r"\d[\d.,]*\s?(€|EUR|USD|GBP|SEK|kr|JPY|MXN|ARS|CLP|COP|円))",
    re.I,
)

_ORDER_ID_RE = re.compile(
    r"(?:#\d{4,}|"
    r"(?:pedido|orden|order|invoice|factura|best[aä]llning|faktura|注文番号)\s*(?:n°|no\.?|#|:|：)\s*[A-Z0-9-]{4,}|"
    r"(?:pedido|orden|order|invoice|factura|best[aä]llning|faktura|注文番号)\s+(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}|"
    r"(?:tracking|rastreo|sp[aå]rning|追跡番号)\s*(?:#|:|：)?\s*(?=[A-Z0-9-]*\d)[A-Z0-9-]{8,})",
    re.I,
)

_RECEIPT_FILENAME_RE = re.compile(
    r"(?:factura|recibo|ticket|comprobante|invoice|receipt|kvitto|faktura|領収書|請求書).*\.pdf$",
    re.I,
)

_COMMERCE_DOMAINS = (
    "stripe.com", "paypal.", "mercadopago.", "amazon.", "ebay.", "dhl.", "ups.com",
    "fedex.com", "postnord.", "klarna.", "rakuten.", "shopify.", "yodobashi.",
    "amiami.", "aliexpress.", "ikea.", "target.com", "apple.com", "steampowered.com",
    "paddle.com", "lemonsqueezy.com", "gumroad.com",
)

_SOCIAL_DOMAINS = (
    "facebook.", "facebookmail.com", "instagram.", "twitter.com", "x.com", "tiktok.",
    "linkedin.", "reddit.", "redditmail.com", "discord.", "twitch.tv", "pinterest.",
    "nextdoor.", "meetup.", "youtube.com", "snapchat.", "threads.net", "mastodon.",
    "deviantart.com", "vsco.co", "tumblr.com",
)

_PROMO_VOCAB_RE = re.compile(
    r"("
    r"\d+\s?%\s*(?:off|de descuento|rabatt)|"
    r"\b(?:cup[oó]n|coupon|promo code|oferta|sale|black friday|cyber monday|"
    r"compra ahora|shop now|[uú]ltimas horas|limited time|env[ií]o gratis en|free shipping on|"
    r"handla nu|kampanj)\b|"
    r"(?:セール|クーポン|キャンペーン|割引|期間限定|今すぐ購入)"
    r")",
    re.I,
)

_DOMAIN_IN_TEXT_RE = re.compile(r"\b([a-z0-9-]+(?:\.[a-z0-9-]+)+)\b", re.I)
_EMAIL_ADDR_RE = re.compile(r"([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})")
_IP_HOST_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class ClassificationResult:
    in_inbox: bool
    is_starred: bool
    is_important: bool
    important_score: int
    is_purchase: bool
    is_spam: bool
    in_trash: bool
    in_draft: bool
    is_sent: bool
    category: str = "primary"


def _domain_of(addr: str) -> str:
    addr = (addr or "").strip().lower()
    if "@" in addr:
        return addr.split("@", 1)[1].strip("<> ,.;:")
    return ""


def _root_domain(host: str) -> str:
    parts = [p for p in (host or "").lower().strip(".").split(".") if p]
    if len(parts) >= 3 and parts[-2] in {"co", "com", "ne", "or", "ac", "go", "gov", "org"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host.lower().strip(".")


def _extract_first_email(raw_val: str) -> str:
    m = _EMAIL_ADDR_RE.search(raw_val or "")
    return m.group(1).lower() if m else ""


def _has_mixed_scripts(text: str) -> bool:
    """Detect Latin mixed with Cyrillic or Greek letters inside the same token (classic homoglyph spoofing)."""
    for tok in re.findall(r"[A-Za-z\u0370-\u03FF\u0400-\u04FF]+", text or ""):
        has_latin = any(("a" <= c <= "z") or ("A" <= c <= "Z") for c in tok)
        has_cyr = any(0x0400 <= ord(c) <= 0x04FF for c in tok)
        has_grk = any(0x0370 <= ord(c) <= 0x03FF for c in tok)
        if has_latin and (has_cyr or has_grk):
            return True
    return False


class _LinkScanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._cur_href: str | None = None
        self._cur_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            href = ""
            for k, v in attrs:
                if k.lower() == "href" and v:
                    href = v
                    break
            self._cur_href = href
            self._cur_text = []

    def handle_data(self, data: str) -> None:
        if self._cur_href is not None:
            self._cur_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._cur_href is not None:
            self.links.append((self._cur_href, "".join(self._cur_text).strip()))
            self._cur_href = None
            self._cur_text = []


_TRUSTED_AUTHSERV_RE = re.compile(r"^(?:[a-z0-9.-]*\.)?google\.com$", re.I)


def _select_trusted_auth_results(msg: email.message.Message) -> str:
    """Return ONLY the topmost Authentication-Results header from a trusted receiver (prevents spoofing)."""
    for header_name in ("Authentication-Results", "ARC-Authentication-Results"):
        values = msg.get_all(header_name, [])
        if not values:
            continue
        for raw_val in values:
            val = str(raw_val).strip()
            if not val:
                continue
            # ARC headers start with "i=N; authserv-id; ..."
            if header_name == "ARC-Authentication-Results" and val.lower().startswith("i="):
                parts = val.split(";", 2)
                authserv = parts[1].strip().split()[0].rstrip(";").lower() if len(parts) >= 2 else ""
            else:
                authserv = val.split(";", 1)[0].strip().split()[0].rstrip(";").lower()
            if authserv and _TRUSTED_AUTHSERV_RE.match(authserv):
                return val.lower()
        # If none matched a trusted authserv-id, only trust empty fallback when no foreign header exists? No: ignore spoofed headers.
    return ""


def extract_headers_from_raw(raw_bytes: bytes) -> dict[str, Any]:
    """Fast header-only extraction from raw RFC 5322 bytes."""
    if not raw_bytes:
        return {}
    msg = email.parser.BytesHeaderParser(policy=email.policy.default).parsebytes(raw_bytes)
    auth_res = _select_trusted_auth_results(msg)
    delivered_to = [_extract_first_email(str(v)) for v in msg.get_all("Delivered-To", [])]
    return {
        "auth_results": auth_res,
        "list_unsubscribe": bool(msg.get("List-Unsubscribe")),
        "list_id": bool(msg.get("List-Id")),
        "precedence": str(msg.get("Precedence") or "").lower(),
        "feedback_id": bool(msg.get("Feedback-ID")),
        "x_campaign": bool(msg.get("X-Campaign") or msg.get("X-Campaign-ID") or msg.get("X-MC-User")),
        "auto_submitted": str(msg.get("Auto-Submitted") or "").lower(),
        "return_path": _extract_first_email(str(msg.get("Return-Path") or "")),
        "reply_to": _extract_first_email(str(msg.get("Reply-To") or "")),
        "delivered_to": [d for d in delivered_to if d],
        "has_message_id": bool(str(msg.get("Message-ID") or "").strip()),
        "raw_from": str(msg.get("From") or "").strip(),
    }


def _check_spam_signals(
    *,
    headers: dict[str, Any],
    from_email: str,
    from_name: str,
    subject: str,
    plain_body: str,
    html_body: str,
    attachment_filenames: list[str],
    has_list_unsubscribe: bool,
) -> bool:
    score = 0
    auth = (headers.get("auth_results") or "").lower()
    if "dmarc=fail" in auth:
        score += 3 if ("p=reject" in auth or "p=quarantine" in auth or "dmarc=fail (p=reject" in auth or "dmarc=fail (p=quarantine" in auth) else 2
    # Simultaneous SPF + DKIM fail (never treat isolated spf=fail as spam!)
    if "spf=fail" in auth and "dkim=fail" in auth:
        score += 2

    from_dom = _root_domain(_domain_of(from_email))
    rp_dom = _root_domain(_domain_of(headers.get("return_path") or ""))
    rt_dom = _root_domain(_domain_of(headers.get("reply_to") or ""))
    if not from_email or "@" not in from_email:
        score += 2
    if headers and not headers.get("has_message_id", True):
        score += 1

    # Brand impersonation with mismatched Reply-To pointing at a free-mail domain
    looks_like_brand = any(bk in (from_name or "").lower() for bk in _BRAND_KEYWORDS)
    if from_dom and rt_dom and rt_dom != from_dom and rt_dom in _FREE_EMAIL_DOMAINS:
        score += 2 if looks_like_brand else 1
    if from_dom and rp_dom and rp_dom != from_dom and rt_dom and rt_dom != from_dom and not has_list_unsubscribe:
        score += 1

    # High-risk attachment extensions from non-major domains
    if any(fn.lower().endswith(_DANGEROUS_EXTENSIONS) for fn in attachment_filenames):
        score += 2

    # Homoglyphs / excessive invisible zero-width obfuscation
    if _has_mixed_scripts(subject) or _has_mixed_scripts(from_dom):
        score += 2
    if len(_ZERO_WIDTH_RE.findall(subject)) >= 4:
        score += 2

    # Phishing link scan (bounded to first 30 KB of HTML for speed)
    body_sample = (plain_body or "")[:2000]
    urgent_phish = bool(_URGENT_PHISHING_RE.search(f"{subject}\n{body_sample}"))
    if html_body and ("<a " in html_body.lower() or "<a\t" in html_body.lower()):
        scanner = _LinkScanner()
        try:
            scanner.feed(html_body[:30000])
        except Exception:
            pass
        suspicious_link = False
        for href, text in scanner.links[:40]:
            parsed_url = urlparse(href.strip())
            if parsed_url.scheme not in {"http", "https"}:
                continue
            href_host = (parsed_url.hostname or "").lower()
            if not href_host:
                continue
            if _IP_HOST_RE.match(href_host):
                suspicious_link = True
                break
            href_root = _root_domain(href_host)
            if href_root in _URL_SHORTENERS and urgent_phish:
                suspicious_link = True
                break
            dom_match = _DOMAIN_IN_TEXT_RE.search(text or "")
            if dom_match:
                text_dom = _root_domain(dom_match.group(1))
                # Only flag clear mismatch where display text is a domain (not brand.com vs cdn.brand.com)
                if text_dom and href_root and text_dom != href_root and "." in text_dom:
                    if not (text_dom.endswith(".com") and href_root.endswith(".com") and text_dom.split(".")[0] in href_root):
                        if urgent_phish or any(bk in text_dom for bk in _BRAND_KEYWORDS):
                            suspicious_link = True
                            break
        if suspicious_link:
            score += 2
    elif urgent_phish and ("http://" in body_sample or any(s in body_sample for s in _URL_SHORTENERS)):
        score += 2

    return score >= 3


def classify_message(
    *,
    account_email: str,
    from_email: str,
    from_name: str,
    to_emails: list[str],
    cc_emails: list[str],
    subject: str,
    plain_body: str,
    html_body: str,
    gmail_labels: list[str],
    attachment_filenames: list[str],
    in_reply_to: str | None = None,
    references: list[str] | None = None,
    headers: dict[str, Any] | None = None,
    vip_senders: set[str] | None = None,
    sender_weight: int = 0,
    replied_to_sender: bool = False,
    participated_in_thread: bool = False,
    is_reply_to_archived_thread: bool = False,
    existing_in_inbox: bool | None = None,
    inbox_override: int | None = None,
    existing_is_starred: bool | None = None,
    important_override: int | None = None,
    spam_override: int | None = None,
) -> ClassificationResult:
    acc_l = (account_email or "").strip().lower()
    from_l = (from_email or "").strip().lower()
    local_part = from_l.split("@", 1)[0] if "@" in from_l else ""
    from_dom = _domain_of(from_l)
    from_root = _root_domain(from_dom)
    to_set = {e.strip().lower() for e in to_emails if e}
    cc_set = {e.strip().lower() for e in cc_emails if e}
    labels = {str(l).upper() for l in (gmail_labels or [])}
    hdr = headers or {}

    in_trash = "TRASH" in labels
    in_draft = "DRAFT" in labels
    is_sent = ("SENT" in labels) or bool(acc_l and from_l == acc_l)

    has_list_unsub = bool(hdr.get("list_unsubscribe"))
    is_bulk = bool(
        has_list_unsub
        or hdr.get("list_id")
        or hdr.get("precedence") in {"bulk", "list"}
        or hdr.get("feedback_id")
        or hdr.get("x_campaign")
    )

    # 1. Spam (strictly isolated; override wins)
    if spam_override is not None:
        is_spam = bool(spam_override)
    elif "SPAM" in labels:
        is_spam = True
    else:
        is_spam = _check_spam_signals(
            headers=hdr,
            from_email=from_l,
            from_name=from_name,
            subject=subject,
            plain_body=plain_body,
            html_body=html_body,
            attachment_filenames=attachment_filenames,
            has_list_unsubscribe=has_list_unsub,
        )

    # 2. Inbox (never includes Spam/Trash/Draft)
    delivered_set = {e.strip().lower() for e in (hdr.get("delivered_to") or [])}
    self_sent = bool(acc_l and from_l == acc_l and (acc_l in to_set or acc_l in cc_set or acc_l in delivered_set))
    if is_spam or in_trash or in_draft:
        in_inbox = False
    elif inbox_override is not None:
        in_inbox = bool(inbox_override)
    elif existing_in_inbox is not None:
        in_inbox = existing_in_inbox
    elif "INBOX" in labels:
        in_inbox = True
    elif self_sent:
        in_inbox = True
    elif is_sent and not self_sent:
        in_inbox = False
    elif is_reply_to_archived_thread and from_l != acc_l:
        in_inbox = True
    elif labels:
        in_inbox = False
    else:
        in_inbox = True

    # 3. Starred (strictly manual; seeded from Gmail STARRED label only when never manually set)
    if is_spam or in_trash:
        is_starred = False
    elif existing_is_starred is not None:
        is_starred = existing_is_starred
    else:
        is_starred = "STARRED" in labels

    # 4. Important (score >= 3, or Gmail IMPORTANT seed; Purchases alone adds 0)
    score = 0
    if not is_spam and not in_trash and not in_draft:
        vips = vip_senders or set()
        if from_l in vips or from_dom in vips or from_root in vips:
            score += 3
        if replied_to_sender or participated_in_thread:
            score += 2
        total_recipients = len(to_set | cc_set)
        if acc_l and acc_l in to_set and 0 < total_recipients <= 5:
            score += 2
        is_critical = bool(_CRITICAL_ALERT_RE.search(f"{subject}\n{(plain_body or '')[:800]}"))
        if is_critical:
            score += 2
        html_len = len(html_body or "")
        is_conversational = (not is_bulk) and (html_len == 0 or (html_len < 6000 and "<table" not in (html_body or "").lower()))
        if is_conversational:
            score += 1
        score += max(-3, min(3, int(sender_weight or 0)))

        if is_bulk:
            score -= 3
        auto_sub = hdr.get("auto_submitted") or ""
        if ("auto-generated" in auto_sub or "auto-replied" in auto_sub) and not is_critical:
            score -= 2
        if local_part in _AUTO_LOCAL_PARTS:
            score -= 2
        if acc_l and (to_set or cc_set) and acc_l not in to_set and acc_l not in cc_set:
            score -= 2

    if is_spam or in_trash or in_draft:
        is_important = False
    elif important_override is not None:
        is_important = bool(important_override)
    else:
        is_important = ("IMPORTANT" in labels) or (score >= 3)

    # 5. Purchases (3-layer cascade, only outside Spam/Trash/Draft)
    is_purchase = False
    if not is_spam and not in_trash and not in_draft:
        text_head = f"{subject}\n{(plain_body or '')[:2200]}"
        layer1 = bool(html_body and _SCHEMA_PURCHASE_RE.search(html_body))
        if layer1:
            is_purchase = True
        else:
            has_intent = bool(_PURCHASE_INTENT_RE.search(text_head))
            has_amount = bool(_CURRENCY_AMOUNT_RE.search(text_head))
            has_order_id = bool(_ORDER_ID_RE.search(text_head))
            has_pdf_receipt = any(_RECEIPT_FILENAME_RE.search(fn or "") for fn in attachment_filenames)
            is_commerce_sender = any(cd in from_dom for cd in _COMMERCE_DOMAINS)

            anchor_families = sum((has_amount, has_order_id, has_pdf_receipt, is_commerce_sender))
            matched_layer2 = (has_intent and anchor_families >= 1) or (anchor_families >= 2 and (has_pdf_receipt or has_order_id))

            if matched_layer2:
                # Layer 3: Negative anti-promo filter
                is_promo = has_list_unsub and bool(_PROMO_VOCAB_RE.search(text_head))
                if is_promo and not (has_amount and has_order_id):
                    is_purchase = False
                else:
                    is_purchase = True

    # 6. Gmail-style Inbox Category (Primary, Promotions, Social, Updates)
    if "CATEGORY_PROMOTIONS" in labels:
        category = "promotions"
    elif "CATEGORY_SOCIAL" in labels:
        category = "social"
    elif "CATEGORY_UPDATES" in labels:
        category = "updates"
    elif "CATEGORY_PERSONAL" in labels:
        category = "primary"
    elif any(sd in from_dom for sd in _SOCIAL_DOMAINS):
        category = "social"
    elif is_bulk and bool(_PROMO_VOCAB_RE.search(f"{subject}\n{(plain_body or '')[:1500]}")):
        category = "promotions"
    elif (
        is_purchase
        or is_bulk
        or ("auto-generated" in (hdr.get("auto_submitted") or ""))
        or (local_part in _AUTO_LOCAL_PARTS)
        or local_part in {"notifications", "notification", "updates", "alerts", "jobalert"}
    ):
        category = "updates"
    else:
        category = "primary"

    return ClassificationResult(
        in_inbox=in_inbox,
        is_starred=is_starred,
        is_important=is_important,
        important_score=score,
        is_purchase=is_purchase,
        is_spam=is_spam,
        in_trash=in_trash,
        in_draft=in_draft,
        is_sent=is_sent,
        category=category,
    )
