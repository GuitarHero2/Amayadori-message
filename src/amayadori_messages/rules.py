"""Custom local filter / rule engine (runs on ingest and retroactively)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from amayadori_messages.models import RuleActions, RuleConditions
from amayadori_messages.text import fold_text


@dataclass
class RuleEvalResult:
    rule_id: str
    rule_name: str
    tags: list[str] = field(default_factory=list)
    emit_event: str | None = None


def normalize_tag(tag: str) -> str:
    cleaned = re.sub(r"\s+", "-", (tag or "").strip().lower())
    return cleaned[:64]


def _any_folded_substring(needles: list[str], haystack_folded: str) -> bool:
    for needle in needles:
        n = fold_text(needle)
        if n and n in haystack_folded:
            return True
    return False


def _matches_domain(from_email: str, domains: list[str]) -> bool:
    email_l = (from_email or "").strip().lower()
    if "@" not in email_l:
        return False
    sender_domain = email_l.rsplit("@", 1)[1]
    for raw_d in domains:
        d = raw_d.strip().lower().lstrip("@")
        if not d:
            continue
        if sender_domain == d or sender_domain.endswith("." + d):
            return True
    return False


_MAX_REGEX_LEN = 200
# Reject obvious catastrophic-backtracking constructs such as (a+)+, (a*)*, (.*)+
_NESTED_QUANTIFIER_RE = re.compile(r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)\s*[+*{]")


def validate_safe_regex(pattern: str | None) -> str | None:
    if not pattern:
        return None
    if len(pattern) > _MAX_REGEX_LEN:
        raise ValueError(f"Regex pattern too long (max {_MAX_REGEX_LEN} characters).")
    if _NESTED_QUANTIFIER_RE.search(pattern):
        raise ValueError("Regex pattern rejected (nested quantifiers can cause runaway backtracking).")
    try:
        re.compile(pattern, flags=re.IGNORECASE | re.MULTILINE)
    except re.error as exc:
        raise ValueError(f"Invalid regex pattern: {exc}") from exc
    return pattern


def _safe_regex_search(pattern: str | None, text: str) -> bool:
    if not pattern:
        return True
    try:
        validate_safe_regex(pattern)
        return re.search(pattern, (text or "")[:20000], flags=re.IGNORECASE | re.MULTILINE) is not None
    except (re.error, ValueError):
        return False


def condition_matches(conditions: RuleConditions, msg: dict[str, Any]) -> bool:
    """Return True if all specified (non-empty) conditions match the message."""
    if conditions.account_emails:
        allowed = {e.strip().lower() for e in conditions.account_emails if e.strip()}
        if (msg.get("account_email") or "").strip().lower() not in allowed:
            return False

    if conditions.from_contains:
        sender_f = msg.get("sender_folded") or fold_text(msg.get("sender_display") or "")
        if not _any_folded_substring(conditions.from_contains, sender_f):
            return False

    if conditions.from_domains:
        if not _matches_domain(msg.get("from_email") or "", conditions.from_domains):
            return False

    if conditions.to_contains:
        rec_f = msg.get("recipients_folded") or ""
        if not _any_folded_substring(conditions.to_contains, rec_f):
            return False

    if conditions.subject_contains:
        subj_f = msg.get("subject_folded") or fold_text(msg.get("subject") or "")
        if not _any_folded_substring(conditions.subject_contains, subj_f):
            return False

    if conditions.body_contains:
        body_f = msg.get("body_folded") or fold_text(msg.get("plain_body") or "")
        if not _any_folded_substring(conditions.body_contains, body_f):
            return False

    if conditions.subject_regex and not _safe_regex_search(conditions.subject_regex, msg.get("subject") or ""):
        return False

    if conditions.body_regex and not _safe_regex_search(conditions.body_regex, msg.get("plain_body") or ""):
        return False

    if conditions.gmail_labels_any:
        msg_labels = {str(lbl).upper() for lbl in (msg.get("gmail_labels") or [])}
        wanted = {str(lbl).upper() for lbl in conditions.gmail_labels_any if str(lbl).strip()}
        if not (msg_labels & wanted):
            return False

    if conditions.languages_any:
        wanted_langs = {str(l).strip().lower() for l in conditions.languages_any if str(l).strip()}
        if (msg.get("language") or "unknown").lower() not in wanted_langs:
            return False

    if conditions.has_attachments is not None:
        if bool(msg.get("has_attachments")) != conditions.has_attachments:
            return False

    return True


def evaluate_rules(rules: list[dict[str, Any]], msg: dict[str, Any]) -> list[RuleEvalResult]:
    """Evaluate enabled rules in priority order against a message dictionary."""
    results: list[RuleEvalResult] = []
    for rule in sorted(rules, key=lambda r: (r.get("priority", 100), r.get("name", ""))):
        if not rule.get("enabled", True):
            continue
        cond = rule["conditions"]
        if isinstance(cond, dict):
            cond = RuleConditions.model_validate(cond)
        act = rule["actions"]
        if isinstance(act, dict):
            act = RuleActions.model_validate(act)
        if condition_matches(cond, msg):
            tags = [t for t in (normalize_tag(raw) for raw in act.add_tags) if t]
            results.append(
                RuleEvalResult(
                    rule_id=rule["id"],
                    rule_name=rule["name"],
                    tags=tags,
                    emit_event=(act.emit_event or "").strip() or None,
                )
            )
    return results
