"""Curated known-company directory mapping root domains to canonical names, colors, and monograms.

Real logos are fetched lazily from live BIMI DNS records (default._bimi.<domain>) and optional
domain favicons, cached locally on disk under data/logos/. This catalog provides instant
branded fallback avatars, canonical labels, and subdomain matching with zero embedded trademarks.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BrandEntry:
    name: str
    color: str
    initials: str


# Multi-part public suffixes so e.g. mail.rakuten-bank.co.jp resolves to rakuten-bank.co.jp
_MULTI_PART_SUFFIXES = {
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp", "ed.jp", "gr.jp", "lg.jp",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk",
    "com.au", "net.au", "org.au", "co.nz",
    "com.br", "com.mx", "co.kr", "com.cn", "co.in", "com.sg", "co.za", "com.tr",
}


def extract_root_domain(domain_or_email: str) -> str:
    s = (domain_or_email or "").strip().lower()
    if "@" in s:
        s = s.rsplit("@", 1)[1]
    s = s.strip(".")
    if not s:
        return ""
    parts = s.split(".")
    if len(parts) <= 2:
        return s
    last_two = ".".join(parts[-2:])
    if last_two in _MULTI_PART_SUFFIXES and len(parts) >= 3:
        return ".".join(parts[-3:])
    return last_two


# Canonical brand entries keyed by root domain
KNOWN_BRANDS: dict[str, BrandEntry] = {
    # Big Tech & Entertainment
    "apple.com": BrandEntry("Apple", "#5c6470", "A"),
    "icloud.com": BrandEntry("Apple", "#5c6470", "A"),
    "amazon.com": BrandEntry("Amazon", "#e08b1b", "a"),
    "amazon.co.jp": BrandEntry("Amazon", "#e08b1b", "a"),
    "amazon.se": BrandEntry("Amazon", "#e08b1b", "a"),
    "amazon.es": BrandEntry("Amazon", "#e08b1b", "a"),
    "amazon.co.uk": BrandEntry("Amazon", "#e08b1b", "a"),
    "google.com": BrandEntry("Google", "#4285f4", "G"),
    "microsoft.com": BrandEntry("Microsoft", "#0078d4", "M"),
    "netflix.com": BrandEntry("Netflix", "#d81f26", "N"),
    "disneyplus.com": BrandEntry("Disney+", "#1b4cc9", "D+"),
    "thewaltdisneycompany.com": BrandEntry("Disney+", "#1b4cc9", "D+"),
    "max.com": BrandEntry("HBO Max", "#4b26d9", "M"),
    "hbomax.com": BrandEntry("HBO Max", "#4b26d9", "H"),
    "tiktok.com": BrandEntry("TikTok", "#222938", "T"),
    "instagram.com": BrandEntry("Instagram", "#c13584", "I"),
    "pinterest.com": BrandEntry("Pinterest", "#d92238", "P"),
    "linkedin.com": BrandEntry("LinkedIn", "#0a66c2", "in"),
    "nextdoor.com": BrandEntry("Nextdoor", "#1e9b4b", "N"),
    "meetup.com": BrandEntry("Meetup", "#e53e4e", "M"),
    "yelp.com": BrandEntry("Yelp", "#d32323", "Y"),
    "cnn.com": BrandEntry("CNN", "#cc0000", "CN"),
    "stackoverflow.com": BrandEntry("Stack Overflow", "#f48024", "SO"),
    "stackoverflow.email": BrandEntry("Stack Overflow", "#f48024", "SO"),
    "vsco.co": BrandEntry("VSCO", "#303642", "V"),

    # Payments, Banking & Finance (Global + EU + UK)
    "paypal.com": BrandEntry("PayPal", "#005ea6", "P"),
    "paypal.se": BrandEntry("PayPal", "#005ea6", "P"),
    "paypal.es": BrandEntry("PayPal", "#005ea6", "P"),
    "chase.com": BrandEntry("Chase", "#117aca", "C"),
    "americanexpress.com": BrandEntry("Amex", "#006fcf", "AX"),
    "aexp.com": BrandEntry("Amex", "#006fcf", "AX"),
    "visa.com": BrandEntry("Visa", "#1a1f71", "V"),
    "stripe.com": BrandEntry("Stripe", "#635bff", "S"),
    "revolut.com": BrandEntry("Revolut", "#2c3448", "R"),
    "wise.com": BrandEntry("Wise", "#1f8f5f", "W"),
    "monzo.com": BrandEntry("Monzo", "#e5534b", "M"),
    "starlingbank.com": BrandEntry("Starling Bank", "#6935d3", "SB"),
    "bunq.com": BrandEntry("bunq", "#2fa86f", "b"),
    "chime.com": BrandEntry("Chime", "#1ec677", "C"),
    "coinbase.com": BrandEntry("Coinbase", "#0052ff", "CB"),
    "robinhood.com": BrandEntry("Robinhood", "#149c46", "RH"),
    "anyfin.com": BrandEntry("Anyfin", "#3646d9", "A"),
    "zen.com": BrandEntry("ZEN.COM", "#2e3545", "Z"),
    "ubb.bg": BrandEntry("United Bulgarian Bank", "#0073b7", "UB"),
    "mufg.jp": BrandEntry("MUFG", "#d70c18", "M"),
    "bk.mufg.jp": BrandEntry("MUFG Bank", "#d70c18", "M"),

    # Retail, Lifestyle & Consumer Brands
    "ikea.com": BrandEntry("IKEA", "#0058a3", "IK"),
    "ikea.se": BrandEntry("IKEA", "#0058a3", "IK"),
    "ikea.es": BrandEntry("IKEA", "#0058a3", "IK"),
    "target.com": BrandEntry("Target", "#cc0000", "T"),
    "ebay.com": BrandEntry("eBay", "#0064d2", "e"),
    "groupon.com": BrandEntry("Groupon", "#53a318", "G"),
    "casetify.com": BrandEntry("CASETiFY", "#2f3545", "C"),
    "clorox.com": BrandEntry("Clorox", "#004b93", "C"),
    "libertylondon.com": BrandEntry("Liberty London", "#4a2c5a", "L"),
    "laderach.com": BrandEntry("Läderach", "#6a3b2a", "L"),
    "untuckit.com": BrandEntry("UNTUCKit", "#2c4c7c", "U"),
    "icebreaker.com": BrandEntry("Icebreaker", "#2f4f4f", "IB"),
    "trekbikes.com": BrandEntry("Trek Bicycle", "#222938", "TR"),
    "miansai.com": BrandEntry("Miansai", "#3e4652", "M"),
    "livwatches.com": BrandEntry("LIV Watches", "#d46a2a", "L"),
    "wilderdog.com": BrandEntry("Wilderdog", "#3c6e47", "W"),

    # SaaS, Security, Logistics, Travel & Services
    "asana.com": BrandEntry("Asana", "#f06a6a", "A"),
    "wix.com": BrandEntry("Wix", "#2b3242", "W"),
    "palantir.com": BrandEntry("Palantir", "#2a303c", "P"),
    "veritas.com": BrandEntry("Veritas", "#b11f29", "V"),
    "icertis.com": BrandEntry("Icertis", "#1f6fb2", "I"),
    "surfshark.com": BrandEntry("Surfshark", "#178a9c", "SS"),
    "nordvpn.com": BrandEntry("NordVPN", "#4687ff", "N"),
    "veriff.com": BrandEntry("Veriff", "#00b493", "V"),
    "talktalk.co.uk": BrandEntry("TalkTalk", "#7b2cbf", "TT"),
    "ups.com": BrandEntry("UPS", "#6b4423", "UP"),
    "marriott.com": BrandEntry("Marriott", "#a6192e", "M"),
    "ancestry.com": BrandEntry("Ancestry", "#689f38", "A"),
    "cliffordchance.com": BrandEntry("Clifford Chance", "#b42025", "CC"),
    "cv-library.co.uk": BrandEntry("CV-Library", "#005eb8", "CV"),
    "openrent.co.uk": BrandEntry("OpenRent", "#3264a8", "OR"),
    "removery.com": BrandEntry("Removery", "#355c7d", "R"),
    "freecash.com": BrandEntry("Freecash", "#00b86b", "FC"),
    "torbox.app": BrandEntry("TorBox", "#20a86b", "TB"),

    # Nonprofits
    "bestfriends.org": BrandEntry("Best Friends", "#f16522", "BF"),
    "nrdc.org": BrandEntry("NRDC", "#1a7f4b", "NR"),
    "cats.org.uk": BrandEntry("Cats Protection", "#6f2c91", "CP"),

    # Nordic / Swedish Brands
    "klarna.com": BrandEntry("Klarna", "#d97a9a", "K"),
    "klarna.se": BrandEntry("Klarna", "#d97a9a", "K"),
    "storytel.com": BrandEntry("Storytel", "#f15a24", "S"),
    "hayppgroup.com": BrandEntry("Haypp Group", "#2f5d62", "HG"),
    "najell.com": BrandEntry("Najell", "#7b6d63", "N"),
    "nltg.com": BrandEntry("Nordic Leisure Travel", "#1e6fa8", "NL"),
    "ving.se": BrandEntry("Ving / NLTG", "#f36f21", "V"),
    "nshift.com": BrandEntry("nShift", "#2b4d8a", "nS"),

    # Japan Banking, Finance, Tech & Retail
    "rakuten-bank.co.jp": BrandEntry("Rakuten Bank", "#bf0000", "楽"),
    "rakuten.co.jp": BrandEntry("Rakuten", "#bf0000", "R"),
    "rakuten-card.co.jp": BrandEntry("Rakuten Card", "#bf0000", "R"),
    "mizuhogroup.com": BrandEntry("Mizuho", "#002b7f", "M"),
    "mizuhobank.co.jp": BrandEntry("Mizuho Bank", "#002b7f", "M"),
    "smbc.co.jp": BrandEntry("SMBC", "#004831", "SM"),
    "smbcnikko.co.jp": BrandEntry("SMBC Nikko", "#004831", "SN"),
    "sonybank.net": BrandEntry("Sony Bank", "#253042", "SB"),
    "moneykit.net": BrandEntry("Sony Bank", "#253042", "SB"),
    "jcb.co.jp": BrandEntry("JCB", "#0c569c", "JC"),
    "matsui.co.jp": BrandEntry("Matsui Securities", "#004ea2", "松"),
    "folio-sec.com": BrandEntry("FOLIO", "#3b4cca", "F"),
    "yamagatabank.co.jp": BrandEntry("Yamagata Bank", "#007a5e", "山"),
    "kitagin.co.jp": BrandEntry("Kitanippon Bank", "#005bac", "北"),
    "hekishin.jp": BrandEntry("Hekikai Shinkin", "#00693e", "碧"),
    "jinushi-jp.com": BrandEntry("JINUSHI", "#1d4e89", "J"),
    "yodobashi.com": BrandEntry("Yodobashi", "#c7000b", "Y"),
    "jr-odekake.net": BrandEntry("JR-West", "#0072bc", "JR"),
    "westjr.co.jp": BrandEntry("JR-West", "#0072bc", "JR"),
    "yahoo.co.jp": BrandEntry("Yahoo! JAPAN", "#ff0033", "Y!"),
    "yahoo.com": BrandEntry("Yahoo!", "#6001d2", "Y!"),
    "dmm.com": BrandEntry("DMM", "#2d3548", "DM"),
    "amiami.com": BrandEntry("AmiAmi", "#e86a17", "あ"),
    "amiami.jp": BrandEntry("AmiAmi", "#e86a17", "あ"),
    "thebase.in": BrandEntry("BASE", "#2b3240", "B"),
    "readyfor.jp": BrandEntry("READYFOR", "#d8334a", "RF"),
    "snaq.me": BrandEntry("snaq.me", "#d47a57", "sq"),
    "gmo.jp": BrandEntry("GMO", "#005bac", "GM"),
    "smarthr.jp": BrandEntry("SmartHR", "#00c4cc", "SH"),
    "geot.jp": BrandEntry("GeoTechnologies", "#1f7a8c", "GT"),
    "cna.ne.jp": BrandEntry("Cable Networks Akita", "#0072bc", "CN"),
    "talkeye.jp": BrandEntry("TalkEye", "#39569c", "TE"),
    "iibc-global.org": BrandEntry("IIBC", "#004b87", "II"),
    "jiasa.org": BrandEntry("JIA", "#4a3f78", "JI"),
}


def lookup_brand(domain_or_email: str) -> tuple[str, BrandEntry | None]:
    root = extract_root_domain(domain_or_email)
    if not root:
        return "", None
    return root, KNOWN_BRANDS.get(root)


def export_catalog() -> dict[str, dict[str, str]]:
    return {
        domain: {"name": b.name, "color": b.color, "initials": b.initials}
        for domain, b in KNOWN_BRANDS.items()
    }
