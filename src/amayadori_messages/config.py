"""Runtime configuration loaded from environment variables and .env."""

from __future__ import annotations

import ipaddress
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SECRETS_BACKENDS = {"dpapi", "file", "key", "aes"}
DEV_CORS_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")


def _default_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def is_loopback_host(host: str) -> bool:
    """True when the bind address only accepts local connections."""
    value = (host or "").strip().strip("[]").lower()
    if value == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AMAYADORI_MSG_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8770
    project_root: Path = Field(default_factory=_default_project_root)
    data_dir: Path = Path("data")
    user_name: str = "User"
    timezone: str = "Europe/Stockholm"
    default_ui_lang: str = "en"

    admin_key: str = ""
    allow_self_registration: bool = False
    allow_delete: bool = True
    # None = auto: docs are enabled only when bound to a loopback address.
    enable_docs: bool | None = None
    # Development mode: additionally allows the Vite dev server origins (:5173).
    dev_mode: bool = False
    rate_limit_per_min: int = 240
    max_request_bytes: int = 1024 * 1024
    secrets_key: str = ""
    enforce_data_acl: bool = False
    trusted_proxies: list[str] = Field(default_factory=list)
    trusted_hosts: list[str] = Field(
        default_factory=lambda: [
            "127.0.0.1",
            "localhost",
            "::1",
            "[::1]",
        ]
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:8770",
            "http://localhost:8770",
        ]
    )
    # "dpapi" (Windows only), "file" (plaintext, chmod 600), or "key"/"aes" (AES-256-GCM with secrets_key)
    secrets_backend: str = "dpapi"

    sync_enabled: bool = True
    sync_interval_seconds: int = 45
    gmail_max_units_per_min: int = 4800
    gmail_backfill_batch_size: int = 25
    gmail_default_credentials_path: Path = Path("data/secrets/gmail_credentials.json")
    gmail_default_token_path: Path = Path("data/secrets/gmail_token.json")

    # Local managed LibreTranslate sidecar (loopback only)
    libretranslate_host: str = "127.0.0.1"
    libretranslate_port: int = 5000
    libretranslate_auto_start: bool = True
    libretranslate_load_only: str = "en,es,sv,ja"

    # Local managed NLLB-200 CTranslate2 sidecar (loopback only, no English pivot)
    nllb_host: str = "127.0.0.1"
    nllb_port: int = 5051
    nllb_default_variant: str = "600m-int8"

    @model_validator(mode="after")
    def _validate_security(self) -> "Settings":
        self.secrets_backend = (self.secrets_backend or "").strip().lower()
        if self.secrets_backend not in SECRETS_BACKENDS:
            raise ValueError(
                f"AMAYADORI_MSG_SECRETS_BACKEND must be one of {sorted(SECRETS_BACKENDS)}, got {self.secrets_backend!r}."
            )
        if self.secrets_backend in {"key", "aes"} and not self.secrets_key:
            raise ValueError(
                "AMAYADORI_MSG_SECRETS_BACKEND=key requires AMAYADORI_MSG_SECRETS_KEY; "
                "refusing to start and silently store secrets in plaintext."
            )
        return self

    @property
    def docs_enabled(self) -> bool:
        if self.enable_docs is not None:
            return self.enable_docs
        # Auto: only on a loopback bind with no reverse proxy configured in front.
        return is_loopback_host(self.host) and not self.trusted_proxies

    @property
    def effective_cors_origins(self) -> list[str]:
        origins = list(self.cors_origins)
        if self.dev_mode:
            origins.extend(o for o in DEV_CORS_ORIGINS if o not in origins)
        return origins

    @property
    def secrets_stored_in_plaintext(self) -> bool:
        if self.secrets_key and self.secrets_backend in {"key", "aes"}:
            return False
        if self.secrets_backend == "dpapi" and sys.platform == "win32":
            return False
        return not self.secrets_key

    def resolve_path(self, path: Path) -> Path:
        return path if path.is_absolute() else (self.project_root / path).resolve()

    @property
    def resolved_data_dir(self) -> Path:
        return self.resolve_path(self.data_dir)

    @property
    def db_path(self) -> Path:
        return self.resolved_data_dir / "messages.db"

    @property
    def raw_dir(self) -> Path:
        return self.resolved_data_dir / "raw"

    @property
    def attachments_dir(self) -> Path:
        return self.resolved_data_dir / "attachments"

    @property
    def logos_dir(self) -> Path:
        return self.resolved_data_dir / "logos"

    @property
    def secrets_dir(self) -> Path:
        return self.resolved_data_dir / "secrets"

    @property
    def web_dist_dir(self) -> Path:
        return self.project_root / "web" / "dist"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
