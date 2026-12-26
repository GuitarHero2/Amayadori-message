"""Authentication and scoped API key dependencies."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status

from amayadori_messages.config import Settings
from amayadori_messages.models import AuthIdentity
from amayadori_messages.repository import MessageRepository
from amayadori_messages.security import constant_time_equals

SESSION_COOKIE_NAME = "amayadori_session"


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            return tok
    x_key = (request.headers.get("x-api-key") or "").strip()
    if x_key:
        return x_key
    cookie_tok = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if cookie_tok:
        return cookie_tok
    return None


def resolve_identity(token: str | None, settings: Settings, repo: MessageRepository) -> AuthIdentity | None:
    if not token:
        return None
    if settings.admin_key and constant_time_equals(token, settings.admin_key):
        return AuthIdentity(id="admin-env", name="Admin", role="admin", auth_type="api_key")
    if token.startswith("am_sess_"):
        sess = repo.lookup_session(token)
        if sess:
            return AuthIdentity(
                id=sess["user_id"],
                name=sess["display_name"] or sess["username"],
                role="admin" if sess["role"] == "admin" else "read",
                auth_type="user",
                username=sess["username"],
                totp_enabled=bool(sess.get("totp_enabled")),
                account_scope=sess["account_scope"],
                tag_scope=sess["tag_scope"],
            )
        return None
    rec = repo.lookup_api_key(token)
    if rec:
        return AuthIdentity(
            id=rec["id"],
            name=rec["name"],
            role="admin" if rec["role"] == "admin" else "read",
            auth_type="api_key",
            account_scope=rec["account_scope"],
            tag_scope=rec["tag_scope"],
        )
    return None


def get_identity(request: Request) -> AuthIdentity:
    settings: Settings = request.app.state.settings
    repo: MessageRepository = request.app.state.repo
    token = _extract_token(request)
    identity = resolve_identity(token, settings, repo)
    if identity is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return identity


def require_admin(identity: AuthIdentity = Depends(get_identity)) -> AuthIdentity:
    if identity.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin scope required for this operation",
        )
    return identity


def scope_args(identity: AuthIdentity) -> tuple[list[str] | None, list[str] | None]:
    return (
        identity.account_scope if identity.account_scope else None,
        identity.tag_scope if identity.tag_scope else None,
    )
