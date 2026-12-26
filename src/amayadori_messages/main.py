"""FastAPI app factory serving /api/v1, /mcp, and the built-in dusk-glass web UI."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from amayadori_messages import __version__
from amayadori_messages.api.deps import SESSION_COOKIE_NAME
from amayadori_messages.api.mcp_routes import mcp_router
from amayadori_messages.api.routes import router as api_v1_router
from amayadori_messages.config import Settings, get_settings
from amayadori_messages.connectors.gmail import GmailConnector
from amayadori_messages.db import Database
from amayadori_messages.events import EventBroker
from amayadori_messages.libretranslate_sidecar import LibreTranslateSidecar
from amayadori_messages.logos import SenderLogoService
from amayadori_messages.nllb_sidecar import NLLBSidecar
from amayadori_messages.oauth import GmailOAuthManager
from amayadori_messages.repository import MessageRepository
from amayadori_messages.security import (
    SecretRedactingFilter,
    apply_windows_data_acl,
    read_secret_file,
    redact_secrets,
    warn_if_windows_admin,
    write_secret_file,
)
from amayadori_messages.storage import BlobStore
from amayadori_messages.sync_service import SyncService
from amayadori_messages.translator import TranslatorService

logger = logging.getLogger("amayadori_messages")


def raw_bytes_check(path: Path) -> bool:
    head = path.read_bytes()[:10]
    return head.startswith(b"AMDPAPI1\n") or head.startswith(b"AMENC1\n")


def _bootstrap_default_gmail_account(settings: Settings, repo: MessageRepository, connector: GmailConnector) -> None:
    """Auto-register the default Gmail account if credentials+token exist in data/secrets/."""
    creds_path = settings.resolve_path(settings.gmail_default_credentials_path)
    token_path = settings.resolve_path(settings.gmail_default_token_path)
    if not token_path.exists():
        return
    # Re-save plaintext token encrypted via DPAPI on Windows if configured
    raw_token = read_secret_file(token_path, secrets_key=settings.secrets_key)
    if settings.secrets_backend == "dpapi" and not raw_bytes_check(token_path):
        write_secret_file(token_path, raw_token, backend="dpapi", secrets_key=settings.secrets_key)
    if creds_path.exists() and settings.secrets_backend == "dpapi":
        raw_creds = read_secret_file(creds_path, secrets_key=settings.secrets_key)
        if not raw_bytes_check(creds_path):
            write_secret_file(creds_path, raw_creds, backend="dpapi", secrets_key=settings.secrets_key)

    existing = repo.list_accounts()
    if any(Path(repo.get_account_raw(a.id)["token_path"]).resolve() == token_path.resolve() for a in existing if repo.get_account_raw(a.id)["token_path"]):
        return

    token_data = json.loads(raw_token)
    email = (token_data.get("account") or "").strip().lower()
    if not email:
        # Ask Gmail profile once for the email address
        try:
            profile = connector.get_profile({"id": "bootstrap", "token_path": str(token_path)})
            email = (profile.get("emailAddress") or "").strip().lower()
        except Exception as exc:
            logger.warning("Could not fetch Gmail profile during bootstrap: %s", exc)
            return
    if email:
        acc = repo.ensure_account(
            email=email,
            provider="gmail",
            display_name=email.split("@", 1)[0],
            credentials_path=str(creds_path),
            token_path=str(token_path),
            enabled=True,
        )
        logger.info("Registered Gmail account: %s (id=%s)", acc.email, acc.id)


def create_app(
    settings: Settings | None = None,
    *,
    connector: GmailConnector | None = None,
    enable_sync_loop: bool | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    cfg.resolved_data_dir.mkdir(parents=True, exist_ok=True)
    cfg.secrets_dir.mkdir(parents=True, exist_ok=True)

    db = Database(cfg.db_path)
    blobs = BlobStore(cfg.raw_dir, cfg.attachments_dir)
    repo = MessageRepository(db, blobs)
    events = EventBroker()
    mail_connector = connector or GmailConnector(
        secrets_backend=cfg.secrets_backend,
        secrets_key=cfg.secrets_key,
        max_units_per_min=cfg.gmail_max_units_per_min,
    )
    sync_on = cfg.sync_enabled if enable_sync_loop is None else enable_sync_loop
    saved_interval = repo.get_meta("sync_interval_seconds")
    eff_interval = int(saved_interval) if (saved_interval and saved_interval.isdigit()) else cfg.sync_interval_seconds
    sync_service = SyncService(
        repo=repo,
        connector=mail_connector,
        events=events,
        interval_seconds=eff_interval,
        backfill_batch_size=cfg.gmail_backfill_batch_size,
        enabled=sync_on,
    )
    logos = SenderLogoService(
        cfg,
        db,
        on_logo_ready=lambda payload: events.publish("logo.ready", payload),
    )

    sidecar = LibreTranslateSidecar(
        cfg,
        host=cfg.libretranslate_host,
        port=cfg.libretranslate_port,
    )
    nllb_sidecar = NLLBSidecar(
        cfg,
        host=cfg.nllb_host,
        port=cfg.nllb_port,
    )
    translator = TranslatorService(cfg, db)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if sync_on and connector is None:
            warn_if_windows_admin(logger)
            apply_windows_data_acl(cfg.resolved_data_dir, logger, enforce=cfg.enforce_data_acl)
            _bootstrap_default_gmail_account(cfg, repo, mail_connector)
        if sync_on and not repo.get_meta("folders_classified_v2"):
            import asyncio as _asyncio
            _asyncio.create_task(_asyncio.to_thread(repo.reclassify_all, parse_raw_headers=False))
        if sync_on and cfg.libretranslate_auto_start:
            active_prov = translator.load_config().provider
            if active_prov == "libretranslate" and sidecar.is_installed():
                try:
                    sidecar.start(load_only=cfg.libretranslate_load_only)
                except Exception as exc:
                    logger.warning("Could not auto-start LibreTranslate sidecar: %s", exc)
            elif active_prov == "nllb" and nllb_sidecar.is_env_ready():
                saved_var = translator.load_config().model or cfg.nllb_default_variant
                saved_dev = repo.get_meta("nllb_device", "auto") or "auto"
                if nllb_sidecar.is_model_downloaded(saved_var):
                    try:
                        nllb_sidecar.start(variant=saved_var, device=saved_dev)
                    except Exception as exc:
                        logger.warning("Could not auto-start NLLB-200 sidecar: %s", exc)
        sync_service.start()
        try:
            yield
        finally:
            events.close_all()
            await sync_service.stop()
            logos.shutdown()
            sidecar.stop()
            nllb_sidecar.stop()

    app = FastAPI(
        title="Amayadori-messages (雨宿りメッセージ)",
        version=__version__,
        description="Read-only self-hosted multilingual email archive server with LLM-friendly REST, SSE, and MCP APIs.",
        lifespan=lifespan,
        docs_url="/docs" if cfg.docs_enabled else None,
        redoc_url="/redoc" if cfg.docs_enabled else None,
        openapi_url="/openapi.json" if cfg.docs_enabled else None,
    )
    app.state.settings = cfg
    app.state.db = db
    app.state.blobs = blobs
    app.state.repo = repo
    app.state.events = events
    app.state.connector = mail_connector
    app.state.sync_service = sync_service
    app.state.oauth = GmailOAuthManager(cfg, repo)
    app.state.logos = logos
    app.state.translator = translator
    app.state.libretranslate = sidecar
    app.state.nllb = nllb_sidecar

    allowed_hosts = list(cfg.trusted_hosts)
    if cfg.host and cfg.host not in {"0.0.0.0", "::"} and cfg.host not in allowed_hosts:
        allowed_hosts.append(cfg.host)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    allowed_origins = set(cfg.effective_cors_origins)

    @app.exception_handler(Exception)
    async def sanitized_exception_handler(request: Request, exc: Exception):
        logger.error("Unhandled error on %s %s: %s", request.method, request.url.path, redact_secrets(str(exc)))
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    # Bounded sliding-window API rate limiter (skipped on SSE stream & static assets)
    rate_lock = threading.Lock()
    rate_buckets: dict[str, deque[float]] = {}
    trusted_proxy_set = set(cfg.trusted_proxies)

    def _effective_client_ip(request: Request) -> str:
        peer = request.client.host if request.client else "unknown"
        if peer in trusted_proxy_set:
            xff = request.headers.get("x-forwarded-for") or ""
            if xff:
                return xff.split(",")[0].strip()
        return peer

    def _is_https_request(request: Request) -> bool:
        if request.url.scheme == "https":
            return True
        peer = request.client.host if request.client else ""
        if peer in trusted_proxy_set and (request.headers.get("x-forwarded-proto") or "").lower() == "https":
            return True
        return False

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next):
        path = request.url.path

        # 1. Request body size limit guard (Content-Length + streaming chunked cap)
        if request.method in {"POST", "PUT", "PATCH"} and path.startswith(("/api/", "/mcp")):
            cl = request.headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > cfg.max_request_bytes:
                return JSONResponse(status_code=413, content={"detail": "Request body too large"})
            orig_receive = request._receive
            seen_bytes = 0

            async def _capped_receive():
                nonlocal seen_bytes
                msg = await orig_receive()
                if msg.get("type") == "http.request":
                    seen_bytes += len(msg.get("body") or b"")
                    if seen_bytes > cfg.max_request_bytes:
                        raise _BodyTooLargeError()
                return msg

            request._receive = _capped_receive

        # 2. Per-IP / per-key API rate limiting (bounded dictionary; hash auth header to avoid retaining token prefixes)
        if cfg.rate_limit_per_min > 0 and path.startswith(("/api/v1/", "/mcp")) and path != "/api/v1/events/stream":
            auth_h = request.headers.get("authorization") or request.headers.get("x-api-key") or ""
            if auth_h:
                bucket_key = f"k:{hashlib.sha256(auth_h.encode('utf-8')).hexdigest()[:16]}"
            else:
                bucket_key = f"ip:{_effective_client_ip(request)}"
            now = time.monotonic()
            with rate_lock:
                if len(rate_buckets) > 4096:
                    stale = [k for k, q in rate_buckets.items() if not q or (now - q[-1]) > 60.0]
                    for k in stale:
                        rate_buckets.pop(k, None)
                    if len(rate_buckets) > 4096:
                        rate_buckets.pop(next(iter(rate_buckets)), None)
                dq = rate_buckets.setdefault(bucket_key, deque())
                while dq and (now - dq[0]) > 60.0:
                    dq.popleft()
                if len(dq) >= cfg.rate_limit_per_min:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "Rate limit exceeded"},
                        headers={"Retry-After": "10"},
                    )
                dq.append(now)

        # 3. CSRF Origin / Sec-Fetch-Site check strictly on cookie-authenticated write requests
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            has_header_auth = bool(
                request.headers.get("authorization") or request.headers.get("x-api-key")
            )
            has_cookie_auth = bool(request.cookies.get(SESSION_COOKIE_NAME))
            if has_cookie_auth and not has_header_auth:
                sfs = (request.headers.get("sec-fetch-site") or "").lower()
                if sfs == "cross-site":
                    return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked"})
                origin = request.headers.get("origin")
                if origin:
                    req_origin = f"{request.url.scheme}://{request.url.netloc}".lower()
                    if origin.lower() != req_origin and origin not in allowed_origins:
                        return JSONResponse(status_code=403, content={"detail": "Origin mismatch blocked"})

        try:
            response = await call_next(request)
        except _BodyTooLargeError:
            return JSONResponse(status_code=413, content={"detail": "Request body too large"})

        # 4. Baseline security headers (preserve custom CSP on /html, /logos, /attachments, /docs)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if path.startswith("/api/v1/messages/") and path.endswith("/html"):
            response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        else:
            response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), usb=(), payment=()",
        )
        if _is_https_request(request):
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        ctype = (response.headers.get("content-type") or "").lower()
        if "text/html" in ctype and path not in {"/docs", "/redoc"} and not path.endswith("/html"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; "
                "object-src 'none'; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; "
                "base-uri 'self'; form-action 'self';",
            )
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.effective_cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    )

    app.include_router(api_v1_router)
    app.include_router(mcp_router)

    dist = cfg.web_dist_dir
    if dist.exists():
        assets_dir = dist / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/") or full_path == "mcp":
                raise HTTPException(status_code=404, detail="Not found")
            if not cfg.docs_enabled and (
                full_path in {"docs", "redoc", "openapi.json"}
                or full_path.startswith(("docs/", "redoc/"))
            ):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_relative_to(dist.resolve()) and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        async def root_hint() -> dict[str, str]:
            return {
                "service": "amayadori-messages",
                "display_name": "雨宿りメッセージ",
                "docs": "/docs",
                "web": "Build the frontend with: cd web && npm.cmd run build",
            }

    return app


class _BodyTooLargeError(Exception):
    pass


def run_cli() -> None:
    cfg = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    redactor = SecretRedactingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(redactor)
    if cfg.secrets_stored_in_plaintext:
        logger.warning(
            "OAuth tokens and secrets will be stored in PLAINTEXT (chmod 600) under %s. "
            "Set AMAYADORI_MSG_SECRETS_BACKEND=key and AMAYADORI_MSG_SECRETS_KEY to encrypt them (AES-256-GCM).",
            cfg.secrets_dir,
        )
    if not cfg.docs_enabled and cfg.enable_docs is None:
        logger.info(
            "API docs (/docs, /openapi.json) auto-disabled (non-loopback host or trusted proxy configured). "
            "Set AMAYADORI_MSG_ENABLE_DOCS=true to force them on."
        )
    app = create_app(cfg)

    class _CleanShutdownServer(uvicorn.Server):
        def handle_exit(self, sig: int, frame) -> None:
            # Close SSE streams immediately BEFORE uvicorn waits for open connections.
            app.state.events.close_all()
            super().handle_exit(sig, frame)

    config = uvicorn.Config(
        app,
        host=cfg.host,
        port=cfg.port,
        reload=False,
        timeout_graceful_shutdown=3,
    )
    server = _CleanShutdownServer(config)
    server.run()


if __name__ == "__main__":
    run_cli()
