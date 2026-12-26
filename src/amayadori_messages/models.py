"""Pydantic schemas for the REST/SSE/MCP API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AddressItem(BaseModel):
    name: str = ""
    email: str = ""


class AttachmentInfo(BaseModel):
    id: str
    filename: str
    content_type: str
    byte_size: int
    sha256: str
    content_id: str | None = None
    is_inline: bool = False
    download_url: str


class MessageSummary(BaseModel):
    id: str
    account_id: str
    account_email: str
    provider_message_id: str
    thread_id: str
    rfc_message_id: str | None = None
    subject: str
    from_name: str
    from_email: str
    sender_display: str
    to: list[AddressItem] = Field(default_factory=list)
    date_utc: str
    snippet: str
    language: str
    has_attachments: bool
    gmail_labels: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    in_inbox: bool = True
    is_starred: bool = False
    is_important: bool = False
    important_score: int = 0
    important_override: int | None = None
    is_purchase: bool = False
    is_spam: bool = False
    spam_override: int | None = None
    category: str = "primary"
    message_count: int = 1
    body: str | None = None
    body_truncated: bool = False


class MessageDetail(BaseModel):
    id: str
    account_id: str
    account_email: str
    provider_message_id: str
    thread_id: str
    rfc_message_id: str | None = None
    in_reply_to: str | None = None
    references: list[str] = Field(default_factory=list)
    subject: str
    from_name: str
    from_email: str
    sender_display: str
    to: list[AddressItem] = Field(default_factory=list)
    cc: list[AddressItem] = Field(default_factory=list)
    date_utc: str
    snippet: str
    body_format: Literal["markdown", "plain", "none"] = "markdown"
    body: str = ""
    body_truncated: bool = False
    has_html: bool = False
    has_remote_images: bool = False
    language: str
    has_attachments: bool
    attachments: list[AttachmentInfo] = Field(default_factory=list)
    gmail_labels: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    in_inbox: bool = True
    is_starred: bool = False
    is_important: bool = False
    important_score: int = 0
    important_override: int | None = None
    is_purchase: bool = False
    is_spam: bool = False
    spam_override: int | None = None
    category: str = "primary"
    raw_download_url: str
    html_preview_url: str | None = None
    size_estimate: int = 0


class MessageListResponse(BaseModel):
    items: list[MessageSummary]
    total: int
    limit: int
    offset: int
    query_used: str | None = None


class ThreadResponse(BaseModel):
    thread_id: str
    subject: str
    message_count: int
    participants: list[str]
    messages: list[MessageDetail]


class AccountResponse(BaseModel):
    id: str
    provider: str
    email: str
    display_name: str
    enabled: bool
    history_id: str | None = None
    backfill_done: bool
    total_messages_estimate: int | None = None
    sync_interval_seconds: int | None = None
    synced_count: int = 0
    last_sync_at: str | None = None
    last_sync_status: str
    last_error: str | None = None
    created_at: str


class AccountPatch(BaseModel):
    display_name: str | None = None
    enabled: bool | None = None
    sync_interval_seconds: int | None = None
    use_global_sync_interval: bool = False


class MessageFlagsPatch(BaseModel):
    in_inbox: bool | None = None
    is_starred: bool | None = None
    important_override: int | None = None
    clear_important_override: bool = False
    spam_override: int | None = None
    clear_spam_override: bool = False


class BulkFlagsRequest(BaseModel):
    message_ids: list[str] = Field(default_factory=list)
    thread_ids: list[str] = Field(default_factory=list)
    in_inbox: bool | None = None
    is_starred: bool | None = None
    important_override: int | None = None
    spam_override: int | None = None


class BulkDeleteRequest(BaseModel):
    message_ids: list[str] = Field(default_factory=list)
    thread_ids: list[str] = Field(default_factory=list)


class RuleConditions(BaseModel):
    account_emails: list[str] = Field(default_factory=list)
    from_contains: list[str] = Field(default_factory=list)
    from_domains: list[str] = Field(default_factory=list)
    to_contains: list[str] = Field(default_factory=list)
    subject_contains: list[str] = Field(default_factory=list)
    body_contains: list[str] = Field(default_factory=list)
    subject_regex: str | None = None
    body_regex: str | None = None
    gmail_labels_any: list[str] = Field(default_factory=list)
    languages_any: list[str] = Field(default_factory=list)
    has_attachments: bool | None = None


class RuleActions(BaseModel):
    add_tags: list[str] = Field(default_factory=list)
    emit_event: str | None = None


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    enabled: bool = True
    priority: int = 100
    conditions: RuleConditions
    actions: RuleActions


class RuleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    priority: int | None = None
    conditions: RuleConditions | None = None
    actions: RuleActions | None = None


class RuleResponse(BaseModel):
    id: str
    name: str
    description: str
    enabled: bool
    priority: int
    conditions: RuleConditions
    actions: RuleActions
    match_count: int
    created_at: str
    updated_at: str


class TagRequest(BaseModel):
    tags: list[str]
    color: str | None = None


class TagSummary(BaseModel):
    name: str
    color: str
    count: int


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role: Literal["admin", "read"] = "read"
    account_scope: list[str] = Field(default_factory=list)
    tag_scope: list[str] = Field(default_factory=list)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class ApiKeyInfo(BaseModel):
    id: str
    name: str
    key_prefix: str
    role: str
    account_scope: list[str]
    tag_scope: list[str]
    enabled: bool
    expires_at: str | None = None
    last_used_at: str | None = None
    created_at: str


class ApiKeyCreated(ApiKeyInfo):
    secret_key: str


class AuthSessionRequest(BaseModel):
    api_key: str


class AuthIdentity(BaseModel):
    id: str
    name: str
    role: Literal["admin", "read"]
    auth_type: Literal["user", "api_key"] = "api_key"
    username: str | None = None
    totp_enabled: bool = False
    account_scope: list[str] = Field(default_factory=list)
    tag_scope: list[str] = Field(default_factory=list)


class AuthStatusResponse(BaseModel):
    has_users: bool
    registration_open: bool
    bootstrap_allowed: bool


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=256)
    display_name: str = ""
    admin_key: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp_code: str | None = Field(default=None, max_length=32)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class UserInfo(BaseModel):
    id: str
    username: str
    display_name: str
    role: Literal["admin", "read"]
    account_scope: list[str] = Field(default_factory=list)
    tag_scope: list[str] = Field(default_factory=list)
    enabled: bool
    totp_enabled: bool = False
    created_at: str
    last_login_at: str | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=256)
    display_name: str = ""
    role: Literal["admin", "read"] = "read"
    account_scope: list[str] = Field(default_factory=list)
    tag_scope: list[str] = Field(default_factory=list)


class UserUpdate(BaseModel):
    display_name: str | None = None
    role: Literal["admin", "read"] | None = None
    enabled: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)
    account_scope: list[str] | None = None
    tag_scope: list[str] | None = None


class SessionInfo(BaseModel):
    token_prefix: str
    user_agent: str
    created_at: str
    expires_at: str
    last_seen_at: str
    is_current: bool = False


class TotpSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class TotpCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class TotpDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=32)


class AuditEventInfo(BaseModel):
    id: str
    event_type: str
    actor: str
    client_ip: str
    detail: str
    created_at: str


class ArchiveStats(BaseModel):
    total_messages: int
    total_threads: int
    total_accounts: int
    total_attachments: int
    total_tags: int
    total_rules: int
    raw_bytes_original: int
    raw_bytes_compressed: int
    languages: dict[str, int]
    gmail_labels: dict[str, int]
    folders: dict[str, int] = Field(default_factory=dict)
    inbox_categories: dict[str, int] = Field(default_factory=dict)
    top_tags: list[TagSummary]
    sync_running: bool
    sync_interval_seconds: int
    user_name: str
    server_version: str
    extras: dict[str, Any] = Field(default_factory=dict)
