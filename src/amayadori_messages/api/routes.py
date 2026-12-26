"""Versioned /api/v1 REST & SSE endpoints (shared by the built-in web UI, apps, and LLM clients)."""

from __future__ import annotations

import asyncio
import base64
import html as html_lib
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from pydantic import BaseModel

from amayadori_messages import __version__
from amayadori_messages.api.deps import (
    SESSION_COOKIE_NAME,
    _extract_token,
    get_identity,
    require_admin,
    resolve_identity,
    scope_args,
)
from amayadori_messages.brands import export_catalog
from amayadori_messages.config import Settings
from amayadori_messages.events import EventBroker
from amayadori_messages.models import (
    AccountPatch,
    AccountResponse,
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyInfo,
    ArchiveStats,
    AuditEventInfo,
    AuthIdentity,
    AuthSessionRequest,
    AuthStatusResponse,
    BulkDeleteRequest,
    BulkFlagsRequest,
    ChangePasswordRequest,
    LoginRequest,
    MessageDetail,
    MessageFlagsPatch,
    MessageListResponse,
    RegisterRequest,
    RuleCreate,
    RuleResponse,
    RuleUpdate,
    SessionInfo,
    TagRequest,
    TagSummary,
    ThreadResponse,
    TotpCodeRequest,
    TotpDisableRequest,
    TotpSetupResponse,
    UserCreate,
    UserInfo,
    UserUpdate,
)
from amayadori_messages.repository import MessageRepository
from amayadori_messages.rules import validate_safe_regex
from amayadori_messages.security import (
    build_totp_uri,
    constant_time_equals,
    generate_totp_secret,
    is_dangerous_attachment,
    redact_secrets,
    sanitize_download_filename,
    sanitize_email_html,
)
from amayadori_messages.storage import BlobStore
from amayadori_messages.sync_service import SyncService
from amayadori_messages.translator import TranslatorError

router = APIRouter(prefix="/api/v1")


def _repo(request: Request) -> MessageRepository:
    return request.app.state.repo


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _blobs(request: Request) -> BlobStore:
    return request.app.state.blobs


def _sync(request: Request) -> SyncService:
    return request.app.state.sync_service


def _events(request: Request) -> EventBroker:
    return request.app.state.events


# --- Health & discovery (public) ---

@router.get("/health", tags=["system"])
async def health(request: Request) -> dict:
    s = _settings(request)
    return {
        "status": "ok",
        "service": "amayadori-messages",
        "display_name": "雨宿りメッセージ",
        "version": __version__,
        "default_ui_lang": s.default_ui_lang,
        "auth_required": True,
        "mcp_endpoint": "/mcp",
    }


# Lightweight in-memory login failure throttle (max 6 failures per 5 min per IP+username)
_LOGIN_LOCK = threading.Lock()
_LOGIN_FAILS: dict[tuple[str, str], list[float]] = {}
_MAX_LOGIN_FAILS = 6
_LOGIN_WINDOW_SEC = 300.0


def _check_login_throttle(ip: str, username: str) -> None:
    key = (ip or "unknown", (username or "").strip().lower())
    now = time.monotonic()
    with _LOGIN_LOCK:
        recent = [t for t in _LOGIN_FAILS.get(key, []) if (now - t) < _LOGIN_WINDOW_SEC]
        _LOGIN_FAILS[key] = recent
        if len(recent) >= _MAX_LOGIN_FAILS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait a few minutes.",
            )


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    trusted = set(_settings(request).trusted_proxies)
    if peer in trusted:
        xff = request.headers.get("x-forwarded-for") or ""
        if xff:
            return xff.split(",")[0].strip()
    return peer


def _is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    peer = request.client.host if request.client else ""
    if peer in set(_settings(request).trusted_proxies):
        return (request.headers.get("x-forwarded-proto") or "").lower() == "https"
    return False


def _record_login_fail(ip: str, username: str) -> None:
    key = (ip or "unknown", (username or "").strip().lower())
    now = time.monotonic()
    with _LOGIN_LOCK:
        if len(_LOGIN_FAILS) > 4096:
            stale = [k for k, ts in _LOGIN_FAILS.items() if not ts or (now - ts[-1]) >= _LOGIN_WINDOW_SEC]
            for k in stale:
                _LOGIN_FAILS.pop(k, None)
            if len(_LOGIN_FAILS) > 4096:
                _LOGIN_FAILS.pop(next(iter(_LOGIN_FAILS)), None)
        recent = [t for t in _LOGIN_FAILS.get(key, []) if (now - t) < _LOGIN_WINDOW_SEC]
        recent.append(now)
        _LOGIN_FAILS[key] = recent


def _clear_login_fail(ip: str, username: str) -> None:
    key = (ip or "unknown", (username or "").strip().lower())
    with _LOGIN_LOCK:
        _LOGIN_FAILS.pop(key, None)


def _is_loopback_client(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in {"127.0.0.1", "::1", "localhost"}


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="strict",
        secure=_is_https(request),
        max_age=60 * 60 * 24 * 30,
        path="/",
    )


# --- Session & User Account auth (accounts + API keys for apps/LLMs) ---

@router.get("/auth/status", response_model=AuthStatusResponse, tags=["auth"])
async def auth_status(request: Request) -> AuthStatusResponse:
    s = _settings(request)
    has_users = _repo(request).count_users() > 0
    return AuthStatusResponse(
        has_users=has_users,
        registration_open=(not has_users) or bool(s.allow_self_registration),
        bootstrap_allowed=(not has_users) and _is_loopback_client(request),
    )


@router.post("/auth/register", response_model=AuthIdentity, status_code=201, tags=["auth"])
async def register_user(payload: RegisterRequest, request: Request, response: Response) -> AuthIdentity:
    s = _settings(request)
    repo = _repo(request)
    has_users = repo.count_users() > 0

    if not has_users:
        # First-run bootstrap creates the admin account: require loopback OR valid admin_key.
        has_valid_admin_key = bool(
            payload.admin_key and s.admin_key and constant_time_equals(payload.admin_key.strip(), s.admin_key)
        )
        if not _is_loopback_client(request) and not has_valid_admin_key:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Initial remote admin setup requires AMAYADORI_MSG_ADMIN_KEY.",
            )
        role = "admin"
    elif s.allow_self_registration:
        role = "read"
    else:
        caller = resolve_identity(_extract_token(request), s, repo)
        if caller is None or caller.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Registration is closed. Ask an admin to create your account.",
            )
        role = "read"

    try:
        user = repo.create_user(
            username=payload.username,
            password=payload.password,
            display_name=payload.display_name,
            role=role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    tok = repo.create_session(user.id, user_agent=request.headers.get("user-agent", ""))
    _set_session_cookie(response, request, tok)
    repo.log_security_event("auth.register", actor=user.username, client_ip=_client_ip(request), detail=f"role={user.role}")
    return AuthIdentity(
        id=user.id,
        name=user.display_name or user.username,
        role=user.role,
        auth_type="user",
        username=user.username,
        totp_enabled=user.totp_enabled,
        account_scope=user.account_scope,
        tag_scope=user.tag_scope,
    )


@router.post("/auth/login", response_model=AuthIdentity, tags=["auth"])
async def login_user(payload: LoginRequest, request: Request, response: Response) -> AuthIdentity:
    client_ip = _client_ip(request)
    repo = _repo(request)
    try:
        _check_login_throttle(client_ip, payload.username)
    except HTTPException:
        repo.log_security_event("auth.lockout", actor=payload.username, client_ip=client_ip, detail="login throttled")
        raise
    user = repo.authenticate_user(payload.username, payload.password)
    if user is None:
        _record_login_fail(client_ip, payload.username)
        repo.log_security_event("auth.login_failed", actor=payload.username, client_ip=client_ip, detail="bad credentials")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    if user.totp_enabled:
        if not payload.totp_code:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="totp_required")
        if not repo.verify_user_totp(user.id, payload.totp_code, secrets_key=_settings(request).secrets_key):
            _record_login_fail(client_ip, payload.username)
            repo.log_security_event("auth.login_failed", actor=user.username, client_ip=client_ip, detail="invalid 2fa code")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA code")
    _clear_login_fail(client_ip, payload.username)
    tok = repo.create_session(user.id, user_agent=request.headers.get("user-agent", ""))
    _set_session_cookie(response, request, tok)
    repo.log_security_event("auth.login", actor=user.username, client_ip=client_ip, detail="ok")
    return AuthIdentity(
        id=user.id,
        name=user.display_name or user.username,
        role=user.role,
        auth_type="user",
        username=user.username,
        totp_enabled=user.totp_enabled,
        account_scope=user.account_scope,
        tag_scope=user.tag_scope,
    )


@router.post("/auth/session", response_model=AuthIdentity, tags=["auth"])
async def create_session(payload: AuthSessionRequest, request: Request, response: Response) -> AuthIdentity:
    identity = resolve_identity(payload.api_key.strip(), _settings(request), _repo(request))
    if identity is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
    _set_session_cookie(response, request, payload.api_key.strip())
    return identity


@router.delete("/auth/session", tags=["auth"])
async def delete_session(request: Request, response: Response) -> dict[str, bool]:
    tok = _extract_token(request)
    if tok and tok.startswith("am_sess_"):
        _repo(request).revoke_session(tok)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/auth/me", response_model=AuthIdentity, tags=["auth"])
async def auth_me(identity: AuthIdentity = Depends(get_identity)) -> AuthIdentity:
    return identity


@router.post("/auth/change-password", tags=["auth"])
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> dict[str, bool]:
    if identity.auth_type != "user":
        raise HTTPException(status_code=400, detail="Only user accounts have passwords.")
    tok = _extract_token(request)
    try:
        ok = _repo(request).change_user_password(
            identity.id,
            payload.current_password,
            payload.new_password,
            keep_token=tok,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=401, detail="Current password is incorrect.")
    _repo(request).log_security_event(
        "auth.password_changed",
        actor=identity.username or identity.name,
        client_ip=_client_ip(request),
    )
    return {"ok": True}


@router.get("/auth/sessions", response_model=list[SessionInfo], tags=["auth"])
async def list_my_sessions(request: Request, identity: AuthIdentity = Depends(get_identity)) -> list[SessionInfo]:
    if identity.auth_type != "user":
        return []
    return _repo(request).list_user_sessions(identity.id, current_token=_extract_token(request))


@router.delete("/auth/sessions/{token_prefix}", tags=["auth"])
async def revoke_my_session(
    token_prefix: str,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> dict[str, bool]:
    if identity.auth_type != "user":
        raise HTTPException(status_code=400, detail="Not a user session.")
    if not _repo(request).revoke_session_by_prefix(identity.id, token_prefix):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"ok": True}


@router.post("/auth/2fa/setup", response_model=TotpSetupResponse, tags=["auth"])
async def totp_setup(request: Request, identity: AuthIdentity = Depends(get_identity)) -> TotpSetupResponse:
    if identity.auth_type != "user":
        raise HTTPException(status_code=400, detail="2FA requires a user account.")
    s = _settings(request)
    secret = generate_totp_secret()
    _repo(request).set_pending_totp_secret(identity.id, secret, backend=s.secrets_backend, secrets_key=s.secrets_key)
    uri = build_totp_uri(secret, identity.username or identity.name)
    return TotpSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/auth/2fa/enable", tags=["auth"])
async def totp_enable(
    payload: TotpCodeRequest,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> dict:
    if identity.auth_type != "user":
        raise HTTPException(status_code=400, detail="2FA requires a user account.")
    recovery = _repo(request).enable_totp(identity.id, payload.code, secrets_key=_settings(request).secrets_key)
    if recovery is None:
        raise HTTPException(status_code=400, detail="Invalid verification code.")
    _repo(request).log_security_event("auth.2fa_enabled", actor=identity.username or identity.name, client_ip=_client_ip(request))
    return {"enabled": True, "recovery_codes": recovery}


@router.post("/auth/2fa/disable", tags=["auth"])
async def totp_disable(
    payload: TotpDisableRequest,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> dict[str, bool]:
    if identity.auth_type != "user":
        raise HTTPException(status_code=400, detail="2FA requires a user account.")
    ok = _repo(request).disable_totp(identity.id, payload.password, payload.code, secrets_key=_settings(request).secrets_key)
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid password or 2FA code.")
    _repo(request).log_security_event("auth.2fa_disabled", actor=identity.username or identity.name, client_ip=_client_ip(request))
    return {"enabled": False}


# --- Admin User Management ---

@router.get("/users", response_model=list[UserInfo], tags=["users"])
async def list_users(request: Request, _: AuthIdentity = Depends(require_admin)) -> list[UserInfo]:
    return _repo(request).list_users()


@router.post("/users", response_model=UserInfo, status_code=201, tags=["users"])
async def create_user_admin(
    payload: UserCreate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> UserInfo:
    try:
        user = _repo(request).create_user(
            username=payload.username,
            password=payload.password,
            display_name=payload.display_name,
            role=payload.role,
            account_scope=payload.account_scope,
            tag_scope=payload.tag_scope,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _repo(request).log_security_event(
        "user.created",
        actor=identity.username or identity.name,
        client_ip=_client_ip(request),
        detail=f"user={user.username} role={user.role}",
    )
    return user


@router.patch("/users/{user_id}", response_model=UserInfo, tags=["users"])
async def update_user_admin(
    user_id: str,
    payload: UserUpdate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> UserInfo:
    try:
        updated = _repo(request).update_user(
            user_id,
            display_name=payload.display_name,
            role=payload.role,
            enabled=payload.enabled,
            password=payload.password,
            account_scope=payload.account_scope,
            tag_scope=payload.tag_scope,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="User not found")
    _repo(request).log_security_event(
        "user.updated",
        actor=identity.username or identity.name,
        client_ip=_client_ip(request),
        detail=f"user={updated.username} role={updated.role} enabled={updated.enabled}",
    )
    return updated


@router.delete("/users/{user_id}", tags=["users"])
async def delete_user_admin(
    user_id: str,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> dict[str, bool]:
    try:
        deleted = _repo(request).delete_user(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="User not found")
    _repo(request).log_security_event(
        "user.deleted",
        actor=identity.username or identity.name,
        client_ip=_client_ip(request),
        detail=f"id={user_id[:8]}",
    )
    return {"ok": True}


# --- Stats & Info ---

@router.get("/stats", response_model=ArchiveStats, tags=["system"])
async def stats(request: Request, identity: AuthIdentity = Depends(get_identity)) -> ArchiveStats:
    acc_scope, tag_scope = scope_args(identity)
    data = _repo(request).get_stats(scope_account_ids=acc_scope, scope_tags=tag_scope)
    s = _settings(request)
    sync = _sync(request)
    return ArchiveStats(
        **data,
        sync_running=sync.is_running,
        sync_interval_seconds=s.sync_interval_seconds,
        user_name=s.user_name,
        server_version=__version__,
    )


# --- Accounts & Sync ---

@router.get("/accounts", response_model=list[AccountResponse], tags=["accounts"])
async def list_accounts(request: Request, identity: AuthIdentity = Depends(get_identity)) -> list[AccountResponse]:
    acc_scope, _ = scope_args(identity)
    return _repo(request).list_accounts(scope_account_ids=acc_scope)


@router.patch("/accounts/{account_id}", response_model=AccountResponse, tags=["accounts"])
async def patch_account(
    account_id: str,
    payload: AccountPatch,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> AccountResponse:
    updated = _repo(request).update_account(
        account_id,
        display_name=payload.display_name,
        enabled=payload.enabled,
        sync_interval_seconds=payload.sync_interval_seconds,
        use_global_sync_interval=payload.use_global_sync_interval,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Account not found")
    if payload.sync_interval_seconds is not None or payload.use_global_sync_interval or payload.enabled is not None:
        _sync(request).notify_schedule_changed()
    return updated


@router.post("/accounts/oauth/gmail/start", tags=["accounts"])
async def gmail_oauth_start(
    request: Request,
    account_id: str | None = Query(default=None),
    display_name: str = Query(default=""),
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    oauth = request.app.state.oauth
    redirect_uri = oauth.build_redirect_uri(
        request.url.scheme,
        request.url.hostname,
        request.url.port,
    )
    try:
        return await asyncio.to_thread(
            oauth.start_flow,
            redirect_uri=redirect_uri,
            display_name=display_name,
            account_id=account_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _oauth_result_page(title: str, subtitle: str, *, is_error: bool = False) -> HTMLResponse:
    accent = "#f29cb8" if is_error else "#8ce0c7"
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html_lib.escape(title)} · 雨宿りメッセージ</title>"
        "<style>"
        "body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
        "padding:24px;font-family:Inter,'Noto Sans JP',system-ui,sans-serif;color:#f4f5fb;"
        "background:linear-gradient(168deg,#1a1d2d 0%,#232138 52%,#2f233f 100%);}"
        ".card{max-width:440px;width:100%;padding:32px 28px;border-radius:26px;text-align:center;"
        "background:rgba(147,146,206,0.22);backdrop-filter:blur(22px);"
        "border:1px solid rgba(214,213,255,0.18);box-shadow:0 18px 42px rgba(9,8,18,0.3);}"
        f".dot{{width:10px;height:10px;border-radius:50%;background:{accent};display:inline-block;margin-bottom:14px;}}"
        "h1{margin:0 0 10px;font-size:1.5rem;letter-spacing:-0.02em;}"
        "p{margin:0 0 22px;color:rgba(235,236,250,0.78);font-size:0.94rem;line-height:1.5;}"
        ".btn{display:inline-block;border:none;border-radius:9999px;padding:11px 22px;"
        "background:#f6f6fc;color:#181a28;font-weight:600;font-size:0.88rem;"
        "text-decoration:none;cursor:pointer;}"
        "</style></head><body><div class='card'>"
        f"<span class='dot'></span><h1>{html_lib.escape(title)}</h1>"
        f"<p>{html_lib.escape(subtitle)}</p>"
        "<a class='btn' href='/'>Return to Amayadori</a>"
        "</div></body></html>"
    )
    return HTMLResponse(content=doc, status_code=(400 if is_error else 200))


@router.get("/accounts/oauth/gmail/callback", response_class=HTMLResponse, tags=["accounts"])
async def gmail_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> HTMLResponse:
    oauth = request.app.state.oauth
    if error:
        if state:
            oauth.pop_pending(state)
        return _oauth_result_page(
            "Authorization cancelled",
            f"Google returned: {error}. You can close this tab and try again anytime.",
            is_error=True,
        )
    if not code or not state:
        return _oauth_result_page(
            "Missing authorization details",
            "Please start Gmail authorization again from Settings.",
            is_error=True,
        )
    try:
        result = await asyncio.to_thread(oauth.complete_flow, state=state, code=code)
    except Exception as exc:
        _repo(request).log_security_event("oauth.failed", actor="oauth", client_ip=_client_ip(request), detail=redact_secrets(str(exc)))
        return _oauth_result_page("Authorization failed", redact_secrets(str(exc)), is_error=True)

    _repo(request).log_security_event(
        "oauth.connected",
        actor=result["email"],
        client_ip=_client_ip(request),
        detail="reauthorized" if result["reauthorized"] else "connected",
    )
    _events(request).publish("account.authorized", result)
    sync = _sync(request)
    if not sync.is_running:
        asyncio.create_task(sync.sync_account(result["account_id"], include_backfill=True))

    verb = "re-authorized" if result["reauthorized"] else "connected"
    return _oauth_result_page(
        "Gmail connected",
        f"{result['email']} is {verb} (read-only) and syncing has started. You can close this tab.",
        is_error=False,
    )


@router.post("/sync/trigger", tags=["sync"])
async def trigger_sync(
    request: Request,
    account_id: str | None = Query(default=None),
    include_backfill: bool = Query(default=True),
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    sync = _sync(request)
    if sync.is_running:
        return {"status": "already_running"}
    if account_id:
        asyncio.create_task(sync.sync_account(account_id, include_backfill=include_backfill))
        return {"status": "started", "account_id": account_id}
    asyncio.create_task(sync.sync_all(include_backfill=include_backfill))
    return {"status": "started"}


@router.post("/admin/reindex", tags=["admin"])
async def reindex(request: Request, _: AuthIdentity = Depends(require_admin)) -> dict:
    result = await asyncio.to_thread(_repo(request).reindex_all)
    _events(request).publish("archive.reindexed", result)
    return result


@router.post("/admin/reclassify", tags=["admin"])
async def reclassify_archive(
    request: Request,
    parse_raw_headers: bool = Query(default=True),
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    result = await asyncio.to_thread(_repo(request).reclassify_all, parse_raw_headers=parse_raw_headers)
    _events(request).publish("archive.reclassified", result)
    return result


@router.post("/admin/backup", tags=["admin"])
async def backup_archive(
    request: Request,
    encrypt: bool = Query(default=False),
    identity: AuthIdentity = Depends(require_admin),
) -> dict:
    s = _settings(request)
    backups_dir = s.resolved_data_dir / "backups"
    try:
        res = await asyncio.to_thread(
            _repo(request).create_backup,
            backups_dir,
            encrypt=encrypt,
            backend=s.secrets_backend,
            secrets_key=s.secrets_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _repo(request).log_security_event(
        "archive.backup",
        actor=identity.username or identity.name,
        client_ip=_client_ip(request),
        detail=f"{res['filename']} encrypted={res['encrypted']}",
    )
    return res


@router.get("/admin/audit-log", response_model=list[AuditEventInfo], tags=["admin"])
async def get_audit_log(
    request: Request,
    limit: int = Query(default=80, ge=1, le=200),
    _: AuthIdentity = Depends(require_admin),
) -> list[AuditEventInfo]:
    return _repo(request).list_security_events(limit=limit)


# --- Messages & Threads ---

@router.get("/messages", response_model=MessageListResponse, tags=["messages"])
async def list_messages(
    request: Request,
    q: str | None = Query(default=None, description="Search query (supports from:, tag:, label:, account:, lang:, has:attachment, after:, before:)"),
    folder: Literal["all_mail", "inbox", "starred", "important", "purchases", "spam"] | None = Query(default=None),
    category: Literal["primary", "promotions", "social", "updates"] | None = Query(default=None),
    account_id: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    gmail_label: str | None = Query(default=None),
    language: str | None = Query(default=None),
    has_attachments: bool | None = Query(default=None),
    after_ts: int | None = Query(default=None),
    before_ts: int | None = Query(default=None),
    exact_diacritics: bool = Query(default=False, description="When true, preserves Spanish/Swedish accents strictly."),
    deduplicate: bool = Query(default=True),
    group_by_thread: bool = Query(default=False),
    include_body: bool = Query(default=False, description="Include body text in list results (compact off by default for LLMs)."),
    body_format: Literal["markdown", "plain", "none"] = Query(default="markdown"),
    max_chars: int = Query(default=1200, ge=100, le=50000),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    identity: AuthIdentity = Depends(get_identity),
) -> MessageListResponse:
    acc_scope, tag_scope = scope_args(identity)
    items, total = _repo(request).search_messages(
        q=q,
        folder=folder,
        category=category,
        account_id=account_id,
        tag=tag,
        gmail_label=gmail_label,
        language=language,
        has_attachments=has_attachments,
        after_ts=after_ts,
        before_ts=before_ts,
        exact_diacritics=exact_diacritics,
        deduplicate=deduplicate,
        group_by_thread=group_by_thread,
        include_body=include_body,
        body_format=body_format,
        max_chars=max_chars,
        limit=limit,
        offset=offset,
        scope_account_ids=acc_scope,
        scope_tags=tag_scope,
    )
    return MessageListResponse(items=items, total=total, limit=limit, offset=offset, query_used=q)


@router.patch("/messages/{message_id}/flags", tags=["messages"])
async def patch_message_flags(
    message_id: str,
    payload: MessageFlagsPatch,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    updated = _repo(request).update_message_flags(
        message_id,
        in_inbox=payload.in_inbox,
        is_starred=payload.is_starred,
        important_override=payload.important_override,
        clear_important_override=payload.clear_important_override,
        spam_override=payload.spam_override,
        clear_spam_override=payload.clear_spam_override,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Message not found")
    _events(request).publish("message.labels_updated", {"message_id": message_id})
    return updated


@router.post("/messages/bulk-flags", tags=["messages"])
async def bulk_update_message_flags(
    payload: BulkFlagsRequest,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    count = _repo(request).bulk_update_flags(
        message_ids=payload.message_ids,
        thread_ids=payload.thread_ids,
        in_inbox=payload.in_inbox,
        is_starred=payload.is_starred,
        important_override=payload.important_override,
        spam_override=payload.spam_override,
    )
    _events(request).publish("message.labels_updated", {"count": count})
    return {"updated": count}


@router.delete("/messages/{message_id}", tags=["messages"])
async def delete_message(
    message_id: str,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> dict:
    if not _settings(request).allow_delete:
        raise HTTPException(status_code=403, detail="Local deletion is disabled (immutable archive mode).")
    res = await asyncio.to_thread(_repo(request).delete_messages, message_ids=[message_id])
    if res["deleted_messages"] == 0:
        raise HTTPException(status_code=404, detail="Message not found")
    _repo(request).log_security_event("messages.deleted", actor=identity.username or identity.name, client_ip=_client_ip(request), detail="count=1")
    _events(request).publish("message.deleted", res)
    return res


@router.post("/messages/bulk-delete", tags=["messages"])
async def bulk_delete_messages(
    payload: BulkDeleteRequest,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> dict:
    if not _settings(request).allow_delete:
        raise HTTPException(status_code=403, detail="Local deletion is disabled (immutable archive mode).")
    res = await asyncio.to_thread(
        _repo(request).delete_messages,
        message_ids=payload.message_ids,
        thread_ids=payload.thread_ids,
    )
    _repo(request).log_security_event("messages.deleted", actor=identity.username or identity.name, client_ip=_client_ip(request), detail=f"count={res['deleted_messages']}")
    _events(request).publish("message.deleted", res)
    return res


@router.get("/messages/{message_id}", response_model=MessageDetail, tags=["messages"])
async def get_message(
    message_id: str,
    request: Request,
    body_format: Literal["markdown", "plain", "none"] = Query(default="markdown"),
    max_chars: int | None = Query(default=None, ge=100, le=200000),
    identity: AuthIdentity = Depends(get_identity),
) -> MessageDetail:
    acc_scope, tag_scope = scope_args(identity)
    msg = _repo(request).get_message(
        message_id,
        body_format=body_format,
        max_chars=max_chars,
        scope_account_ids=acc_scope,
        scope_tags=tag_scope,
    )
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    return msg


@router.get("/messages/{message_id}/raw", tags=["messages"])
async def download_raw(
    message_id: str,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> Response:
    acc_scope, tag_scope = scope_args(identity)
    rec = _repo(request).get_message_raw_access(message_id, scope_account_ids=acc_scope, scope_tags=tag_scope)
    if not rec:
        raise HTTPException(status_code=404, detail="Message not found")
    raw_bytes = _blobs(request).read_raw_eml(rec["raw_rel_path"])
    return Response(
        content=raw_bytes,
        media_type="message/rfc822",
        headers={
            "Content-Disposition": f'attachment; filename="message-{message_id[:12]}.eml"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/messages/{message_id}/html", response_class=HTMLResponse, tags=["messages"])
async def preview_sanitized_html(
    message_id: str,
    request: Request,
    allow_remote_images: bool = Query(default=False),
    translate_to: str | None = Query(default=None),
    translate_from: str = Query(default="auto"),
    identity: AuthIdentity = Depends(get_identity),
) -> HTMLResponse:
    acc_scope, tag_scope = scope_args(identity)
    rec = _repo(request).get_message_raw_access(message_id, scope_account_ids=acc_scope, scope_tags=tag_scope)
    if not rec:
        raise HTTPException(status_code=404, detail="Message not found")
    raw_html = rec["html_body"] or f"<pre>{html_lib.escape(rec['plain_body'] or '')}</pre>"
    cid_map: dict[str, str] = {}
    if "cid:" in raw_html.lower():
        detail = _repo(request).get_message(message_id, body_format="none", scope_account_ids=acc_scope, scope_tags=tag_scope)
        if detail:
            for att in detail.attachments:
                if att.content_id and att.content_type.lower() in {"image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp"} and att.byte_size <= 2 * 1024 * 1024:
                    att_rec = _repo(request).get_attachment(att.id, scope_account_ids=acc_scope, scope_tags=tag_scope)
                    if att_rec:
                        p = _blobs(request).attachment_path(att_rec["storage_rel_path"])
                        if p.exists():
                            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                            cid_map[att.content_id] = f"data:{att.content_type.lower()};base64,{b64}"
    safe_body, blocked, safe_css = sanitize_email_html(
        raw_html,
        message_id=message_id,
        allow_remote_images=allow_remote_images,
        cid_resolver=cid_map,
    )
    if translate_to:
        try:
            safe_body = await asyncio.to_thread(
                request.app.state.translator.translate_html,
                message_id=message_id,
                safe_html=safe_body,
                target_lang=translate_to,
                source_lang=translate_from,
            )
            # Re-sanitize translated HTML so untrusted translator output can never inject scripts/handlers.
            safe_body, _, _ = sanitize_email_html(
                safe_body,
                message_id=message_id,
                allow_remote_images=allow_remote_images,
                cid_resolver=cid_map,
            )
        except TranslatorError:
            pass
    img_csp = "data: https: http:" if allow_remote_images else "data:"
    email_style = f"<style>{safe_css}</style>" if safe_css else ""
    nonce = secrets.token_urlsafe(16)
    safe_msg_id_js = json.dumps(message_id)
    resize_script = (
        f"<script nonce='{nonce}'>"
        "(function(){"
        f"var id={safe_msg_id_js};"
        "function send(){"
        "var r=document.getElementById('__amayadori_root');"
        "var rh=r?Math.max(r.scrollHeight,r.getBoundingClientRect().height):0;"
        "var h=Math.max(rh,document.body?document.body.scrollHeight:0);"
        "parent.postMessage({type:'amayadori-frame-height',id:id,height:Math.ceil(h+48)},'*');"
        "}"
        "window.addEventListener('load',send);"
        "window.addEventListener('resize',send);"
        "document.addEventListener('DOMContentLoaded',function(){"
        "var r=document.getElementById('__amayadori_root');"
        "if(r&&typeof ResizeObserver!=='undefined'){new ResizeObserver(send).observe(r);}"
        "var imgs=document.getElementsByTagName('img');"
        "for(var i=0;i<imgs.length;i++){imgs[i].addEventListener('load',send);imgs[i].addEventListener('error',send);}"
        "send();"
        "});"
        "setTimeout(send,80);setTimeout(send,300);setTimeout(send,900);setTimeout(send,1800);"
        "})();"
        "</script>"
    )
    doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta name='referrer' content='no-referrer'>"
        "<style>"
        "*,*::before,*::after{box-sizing:border-box;}"
        "html,body{background:#ffffff;color:#1b1d29;margin:0;padding:0;width:100%;max-width:100%;height:auto !important;min-height:0 !important;overflow-x:auto;}"
        "body{font-family:Inter,'Noto Sans JP',system-ui,sans-serif;padding:24px 28px;"
        "line-height:1.55;word-wrap:break-word;overflow-wrap:anywhere;}"
        "#__amayadori_root{display:flow-root;width:100%;height:auto;min-height:0;}"
        "img{max-width:100% !important;height:auto !important;}table{max-width:100% !important;}"
        "blockquote{border-left:3px solid #cfd4e8;margin:12px 0;padding-left:12px;color:#525870;}"
        "@media (max-width:640px){"
        "body{padding:12px 10px !important;}"
        "table,tbody,thead,tr,td,th,div,section,center{max-width:100% !important;}"
        "table[width]{width:100% !important;height:auto !important;}"
        "td[width],th[width]{width:auto !important;}"
        "pre,code{white-space:pre-wrap !important;word-break:break-word !important;}"
        "}"
        "</style>"
        f"{email_style}</head>"
        f"<body><div id='__amayadori_root'>{safe_body}</div>{resize_script}</body></html>"
    )
    return HTMLResponse(
        content=doc,
        headers={
            "Content-Security-Policy": (
                f"default-src 'none'; img-src {img_csp}; style-src 'unsafe-inline'; "
                f"script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'; frame-ancestors 'self';"
            ),
            "X-Frame-Options": "SAMEORIGIN",
            "X-Content-Type-Options": "nosniff",
            "X-Blocked-Remote-Images": str(blocked),
        },
    )


@router.get("/messages/{message_id}/cid/{cid}", tags=["messages"])
async def get_inline_cid(
    message_id: str,
    cid: str,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> FileResponse:
    acc_scope, tag_scope = scope_args(identity)
    att = _repo(request).get_inline_attachment_by_cid(
        message_id, cid, scope_account_ids=acc_scope, scope_tags=tag_scope
    )
    if not att:
        raise HTTPException(status_code=404, detail="Inline asset not found")
    path = _blobs(request).attachment_path(att["storage_rel_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored blob missing")
    return FileResponse(
        path,
        media_type=att["content_type"],
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none';",
        },
    )


@router.get("/attachments/{attachment_id}", tags=["messages"])
async def download_attachment(
    attachment_id: str,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> FileResponse:
    from urllib.parse import quote as _url_quote

    acc_scope, tag_scope = scope_args(identity)
    att = _repo(request).get_attachment(attachment_id, scope_account_ids=acc_scope, scope_tags=tag_scope)
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    path: Path = _blobs(request).attachment_path(att["storage_rel_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored blob missing")
    safe_filename = sanitize_download_filename(att["filename"])
    ascii_fallback = safe_filename.encode("ascii", errors="ignore").decode("ascii").strip() or "attachment.bin"
    dangerous = is_dangerous_attachment(safe_filename)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{_url_quote(safe_filename)}"
        ),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none';",
    }
    if dangerous:
        headers["X-Dangerous-Attachment"] = "true"
    return FileResponse(
        path,
        media_type=("application/octet-stream" if dangerous else (att["content_type"] or "application/octet-stream")),
        headers=headers,
    )


@router.get("/threads/{thread_id}", response_model=ThreadResponse, tags=["messages"])
async def get_thread(
    thread_id: str,
    request: Request,
    body_format: Literal["markdown", "plain", "none"] = Query(default="markdown"),
    max_chars: int | None = Query(default=None, ge=100, le=200000),
    identity: AuthIdentity = Depends(get_identity),
) -> ThreadResponse:
    acc_scope, tag_scope = scope_args(identity)
    thread = _repo(request).get_thread(
        thread_id,
        body_format=body_format,
        max_chars=max_chars,
        scope_account_ids=acc_scope,
        scope_tags=tag_scope,
    )
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    return thread


# --- Tags ---

@router.get("/tags", response_model=list[TagSummary], tags=["tags"])
async def list_tags(request: Request, identity: AuthIdentity = Depends(get_identity)) -> list[TagSummary]:
    acc_scope, tag_scope = scope_args(identity)
    return _repo(request).list_tags(scope_account_ids=acc_scope, scope_tags=tag_scope)


@router.post("/messages/{message_id}/tags", tags=["tags"])
async def add_message_tags(
    message_id: str,
    payload: TagRequest,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    try:
        tags = _repo(request).add_tags_to_message(message_id, payload.tags, color=payload.color)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Message not found") from exc
    _events(request).publish("message.tags_updated", {"message_id": message_id, "tags": tags})
    return {"message_id": message_id, "tags": tags}


@router.delete("/messages/{message_id}/tags/{tag_name}", tags=["tags"])
async def remove_message_tag(
    message_id: str,
    tag_name: str,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    tags = _repo(request).remove_tag_from_message(message_id, tag_name)
    _events(request).publish("message.tags_updated", {"message_id": message_id, "tags": tags})
    return {"message_id": message_id, "tags": tags}


# --- Custom Filter Rules ---

@router.get("/rules", response_model=list[RuleResponse], tags=["rules"])
async def list_rules(request: Request, _: AuthIdentity = Depends(get_identity)) -> list[RuleResponse]:
    return _repo(request).list_rules()


@router.post("/rules", response_model=RuleResponse, status_code=201, tags=["rules"])
async def create_rule(
    payload: RuleCreate,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> RuleResponse:
    try:
        validate_safe_regex(payload.conditions.subject_regex)
        validate_safe_regex(payload.conditions.body_regex)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _repo(request).create_rule(
        name=payload.name,
        description=payload.description,
        enabled=payload.enabled,
        priority=payload.priority,
        conditions=payload.conditions,
        actions=payload.actions,
    )


@router.patch("/rules/{rule_id}", response_model=RuleResponse, tags=["rules"])
async def update_rule(
    rule_id: str,
    payload: RuleUpdate,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> RuleResponse:
    if payload.conditions is not None:
        try:
            validate_safe_regex(payload.conditions.subject_regex)
            validate_safe_regex(payload.conditions.body_regex)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    updated = _repo(request).update_rule(
        rule_id,
        name=payload.name,
        description=payload.description,
        enabled=payload.enabled,
        priority=payload.priority,
        conditions=payload.conditions,
        actions=payload.actions,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Rule not found")
    return updated


@router.delete("/rules/{rule_id}", tags=["rules"])
async def delete_rule(
    rule_id: str,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict[str, bool]:
    if not _repo(request).delete_rule(rule_id):
        raise HTTPException(status_code=404, detail="Rule not found")
    return {"ok": True}


@router.post("/rules/rerun", tags=["rules"])
async def rerun_rules(request: Request, _: AuthIdentity = Depends(require_admin)) -> dict[str, int]:
    result = await asyncio.to_thread(_repo(request).rerun_all_rules)
    _events(request).publish("rules.rerun", result)
    return result


# --- API Keys (scoped keys for LLMs & companion Amayadori apps) ---

@router.get("/api-keys", response_model=list[ApiKeyInfo], tags=["auth"])
async def list_api_keys(request: Request, _: AuthIdentity = Depends(require_admin)) -> list[ApiKeyInfo]:
    return _repo(request).list_api_keys()


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201, tags=["auth"])
async def create_api_key(
    payload: ApiKeyCreate,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> ApiKeyCreated:
    info, secret = _repo(request).create_api_key(
        name=payload.name,
        role=payload.role,
        account_scope=payload.account_scope,
        tag_scope=payload.tag_scope,
        expires_in_days=payload.expires_in_days,
    )
    _repo(request).log_security_event("api_key.created", actor=identity.username or identity.name, client_ip=_client_ip(request), detail=f"name={info.name} role={info.role}")
    return ApiKeyCreated(**info.model_dump(), secret_key=secret)


@router.delete("/api-keys/{key_id}", tags=["auth"])
async def revoke_api_key(
    key_id: str,
    request: Request,
    identity: AuthIdentity = Depends(require_admin),
) -> dict[str, bool]:
    if not _repo(request).revoke_api_key(key_id):
        raise HTTPException(status_code=404, detail="API key not found")
    _repo(request).log_security_event("api_key.revoked", actor=identity.username or identity.name, client_ip=_client_ip(request), detail=f"id={key_id[:8]}")
    return {"ok": True}


# --- Real-time Events (SSE) ---

@router.get("/events/stream", tags=["events"])
async def stream_events(request: Request, _: AuthIdentity = Depends(get_identity)) -> StreamingResponse:
    return StreamingResponse(
        _events(request).subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# --- Sender Logos (non-blocking local BIMI cache + optional favicon fallback) ---

class LogoSettingsPayload(BaseModel):
    cache_locally: bool


@router.get("/logos/catalog", tags=["logos"])
async def logos_catalog(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    logos = request.app.state.logos
    return {
        "brands": export_catalog(),
        "cached": logos.cached_sources(),
        "missing": logos.missing_domains(),
        "stats": logos.stats(),
    }


@router.get("/settings/logos", tags=["logos"])
async def get_logo_settings(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    return {"cache_locally": request.app.state.logos.cache_locally_enabled()}


@router.put("/settings/logos", tags=["logos"])
async def update_logo_settings(
    payload: LogoSettingsPayload,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    return {"cache_locally": request.app.state.logos.set_cache_locally(payload.cache_locally)}


@router.get("/logos/stats", tags=["logos"])
async def logos_stats(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    return request.app.state.logos.stats()


@router.post("/logos/clear", tags=["logos"])
async def clear_logos(request: Request, _: AuthIdentity = Depends(require_admin)) -> dict:
    return request.app.state.logos.clear_cache()


@router.get("/logos/{domain}", tags=["logos"])
async def get_sender_logo(
    domain: str,
    request: Request,
    favicon: bool = Query(default=False, description="Allow cached high-res favicon fallback if domain has no BIMI record."),
    _: AuthIdentity = Depends(get_identity),
) -> Response:
    """Serve cached logo in <1ms. Never blocks the request thread on external DNS/HTTPS."""
    logos = request.app.state.logos
    resolved, is_miss = logos.get_cached(domain, allow_favicon=favicon)
    if resolved:
        return FileResponse(
            resolved.file_path,
            media_type=resolved.content_type,
            headers={
                "Cache-Control": "private, max-age=604800",
                "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline';",
                "X-Content-Type-Options": "nosniff",
                "X-Logo-Source": resolved.source,
                "X-Logo-VMC": "true" if resolved.has_vmc else "false",
            },
        )
    if not is_miss:
        logos.enqueue_fetch(domain, allow_favicon=favicon)
    raise HTTPException(status_code=404, detail="Logo not cached yet")


# --- Custom Sync Timer ---

class SyncSettingsPayload(BaseModel):
    interval_seconds: int


@router.get("/settings/sync", tags=["sync"])
async def get_sync_settings(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    sync = _sync(request)
    return {
        "interval_seconds": sync.interval_seconds,
        "min_interval_seconds": 10,
        "max_interval_seconds": 3600,
        "recommended_fast_seconds": 15,
    }


@router.put("/settings/sync", tags=["sync"])
async def update_sync_settings(
    payload: SyncSettingsPayload,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    clamped = _sync(request).set_interval_seconds(payload.interval_seconds)
    _repo(request).set_meta("sync_interval_seconds", str(clamped))
    return {
        "interval_seconds": clamped,
        "min_interval_seconds": 10,
        "max_interval_seconds": 3600,
        "recommended_fast_seconds": 15,
    }


# --- Email Translation (pluggable: openai_compat / deepl / libretranslate, SQLite cached) ---

class TranslatorSettingsPayload(BaseModel):
    provider: Literal["off", "nllb", "openai_compat", "deepl", "libretranslate"]
    base_url: str = ""
    model: str = ""
    api_key: str | None = None
    clear_api_key: bool = False
    exclude_sensitive: bool | None = None


class TranslateRequestPayload(BaseModel):
    target_lang: str
    source_lang: str = "auto"
    force: bool = False


@router.get("/settings/translator", tags=["translator"])
async def get_translator_settings(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    return request.app.state.translator.public_config()


@router.put("/settings/translator", tags=["translator"])
async def update_translator_settings(
    payload: TranslatorSettingsPayload,
    request: Request,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    try:
        return request.app.state.translator.save_config(
            provider=payload.provider,
            base_url=payload.base_url,
            model=payload.model,
            api_key=payload.api_key,
            clear_api_key=payload.clear_api_key,
            exclude_sensitive=payload.exclude_sensitive,
        )
    except TranslatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class LibreTranslateStartPayload(BaseModel):
    load_only: str | None = None
    use_as_provider: bool = True


@router.get("/translator/libretranslate/status", tags=["translator"])
async def libretranslate_status(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    return await asyncio.to_thread(request.app.state.libretranslate.status)


@router.post("/translator/libretranslate/start", tags=["translator"])
async def libretranslate_start(
    request: Request,
    payload: LibreTranslateStartPayload | None = None,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    sidecar = request.app.state.libretranslate
    cfg = _settings(request)
    langs = (payload.load_only if payload and payload.load_only else cfg.libretranslate_load_only)
    try:
        st = await asyncio.to_thread(sidecar.start, load_only=langs)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload is None or payload.use_as_provider:
        request.app.state.translator.save_config(
            provider="libretranslate",
            base_url=sidecar.base_url,
        )
    return st


@router.post("/translator/libretranslate/stop", tags=["translator"])
async def libretranslate_stop(request: Request, _: AuthIdentity = Depends(require_admin)) -> dict:
    return await asyncio.to_thread(request.app.state.libretranslate.stop)


class NLLBStartPayload(BaseModel):
    variant: str = "600m-int8"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    use_as_provider: bool = True


@router.get("/translator/nllb/status", tags=["translator"])
async def nllb_status(request: Request, _: AuthIdentity = Depends(get_identity)) -> dict:
    return await asyncio.to_thread(request.app.state.nllb.status)


@router.post("/translator/nllb/start", tags=["translator"])
async def nllb_start(
    request: Request,
    payload: NLLBStartPayload | None = None,
    _: AuthIdentity = Depends(require_admin),
) -> dict:
    nllb = request.app.state.nllb
    variant = payload.variant if payload else _settings(request).nllb_default_variant
    device = payload.device if payload else (_repo(request).get_meta("nllb_device", "auto") or "auto")
    _repo(request).set_meta("nllb_device", device)
    try:
        st = await asyncio.to_thread(nllb.start, variant=variant, device=device)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload is None or payload.use_as_provider:
        request.app.state.translator.save_config(
            provider="nllb",
            base_url=nllb.base_url,
            model=st.get("active_variant") or variant,
        )
    return st


@router.post("/translator/nllb/stop", tags=["translator"])
async def nllb_stop(request: Request, _: AuthIdentity = Depends(require_admin)) -> dict:
    return await asyncio.to_thread(request.app.state.nllb.stop)


@router.post("/messages/{message_id}/translate", tags=["translator"])
async def translate_message_endpoint(
    message_id: str,
    payload: TranslateRequestPayload,
    request: Request,
    identity: AuthIdentity = Depends(get_identity),
) -> dict:
    acc_scope, tag_scope = scope_args(identity)
    msg = _repo(request).get_message(
        message_id,
        body_format="plain",
        max_chars=12000,
        scope_account_ids=acc_scope,
        scope_tags=tag_scope,
    )
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    translator = request.app.state.translator
    try:
        res = await asyncio.to_thread(
            translator.translate_message,
            message_id=msg.id,
            subject=msg.subject,
            body=msg.body or msg.snippet,
            target_lang=payload.target_lang,
            source_lang=payload.source_lang,
            force=payload.force,
        )
    except TranslatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "message_id": res.message_id,
        "target_lang": res.target_lang,
        "provider": res.provider,
        "translated_subject": res.translated_subject,
        "translated_body": res.translated_body,
        "cached": res.cached,
    }
