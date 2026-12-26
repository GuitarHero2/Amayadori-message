"""Runtime configuration loaded from environment variables and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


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
    enable_docs: bool = True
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
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ]
    )
    secrets_backend: str = "dpapi"  # "dpapi" on Windows, "file" fallback elsewhere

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
