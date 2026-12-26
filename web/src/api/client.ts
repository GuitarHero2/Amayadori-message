/** Typed REST + SSE client talking strictly to /api/v1 (same contract any external client uses). */

export interface AddressItem {
  name: string;
  email: string;
}

export interface AttachmentInfo {
  id: string;
  filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
  content_id: string | null;
  is_inline: boolean;
  download_url: string;
}

export type MailFolder = "all_mail" | "inbox" | "starred" | "important" | "purchases" | "spam";
export type InboxCategory = "primary" | "promotions" | "social" | "updates";

export interface MessageSummary {
  id: string;
  account_id: string;
  account_email: string;
  provider_message_id: string;
  thread_id: string;
  subject: string;
  from_name: string;
  from_email: string;
  sender_display: string;
  to: AddressItem[];
  date_utc: string;
  snippet: string;
  language: string;
  has_attachments: boolean;
  gmail_labels: string[];
  tags: string[];
  in_inbox: boolean;
  is_starred: boolean;
  is_important: boolean;
  important_score: number;
  important_override: number | null;
  is_purchase: boolean;
  is_spam: boolean;
  spam_override: number | null;
  category: InboxCategory;
  message_count: number;
}

export interface MessageDetail extends MessageSummary {
  cc: AddressItem[];
  body_format: string;
  body: string;
  body_truncated: boolean;
  has_html: boolean;
  has_remote_images: boolean;
  attachments: AttachmentInfo[];
  raw_download_url: string;
  html_preview_url: string | null;
  size_estimate: number;
}

export interface ThreadResponse {
  thread_id: string;
  subject: string;
  message_count: number;
  participants: string[];
  messages: MessageDetail[];
}

export interface MessageListResponse {
  items: MessageSummary[];
  total: number;
  limit: number;
  offset: number;
  query_used: string | null;
}

export interface AccountInfo {
  id: string;
  provider: string;
  email: string;
  display_name: string;
  enabled: boolean;
  history_id: string | null;
  backfill_done: boolean;
  total_messages_estimate: number | null;
  sync_interval_seconds: number | null;
  synced_count: number;
  last_sync_at: string | null;
  last_sync_status: string;
  last_error: string | null;
}

export interface TagSummary {
  name: string;
  color: string;
  count: number;
}

export interface RuleConditions {
  account_emails: string[];
  from_contains: string[];
  from_domains: string[];
  to_contains: string[];
  subject_contains: string[];
  body_contains: string[];
  subject_regex: string | null;
  body_regex: string | null;
  gmail_labels_any: string[];
  languages_any: string[];
  has_attachments: boolean | null;
}

export interface RuleActions {
  add_tags: string[];
  emit_event: string | null;
}

export interface RuleInfo {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  priority: number;
  conditions: RuleConditions;
  actions: RuleActions;
  match_count: number;
  created_at: string;
  updated_at: string;
}

export interface ApiKeyInfo {
  id: string;
  name: string;
  key_prefix: string;
  role: string;
  account_scope: string[];
  tag_scope: string[];
  enabled: boolean;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiKeyCreated extends ApiKeyInfo {
  secret_key: string;
}

export interface AuthIdentity {
  id: string;
  name: string;
  role: "admin" | "read";
  auth_type: "user" | "api_key";
  username?: string | null;
  totp_enabled?: boolean;
  account_scope: string[];
  tag_scope: string[];
}

export interface SessionInfo {
  token_prefix: string;
  user_agent: string;
  created_at: string;
  expires_at: string;
  last_seen_at: string;
  is_current: boolean;
}

export interface AuditEventInfo {
  id: string;
  event_type: string;
  actor: string;
  client_ip: string;
  detail: string;
  created_at: string;
}

export interface AuthStatusResponse {
  has_users: boolean;
  registration_open: boolean;
  bootstrap_allowed: boolean;
}

export interface UserInfo {
  id: string;
  username: string;
  display_name: string;
  role: "admin" | "read";
  account_scope: string[];
  tag_scope: string[];
  enabled: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface ArchiveStats {
  total_messages: number;
  total_threads: number;
  total_accounts: number;
  total_attachments: number;
  total_tags: number;
  total_rules: number;
  raw_bytes_original: number;
  raw_bytes_compressed: number;
  languages: Record<string, number>;
  gmail_labels: Record<string, number>;
  folders: Record<string, number>;
  inbox_categories: Record<string, number>;
  top_tags: TagSummary[];
  sync_running: boolean;
  sync_interval_seconds: number;
  user_name: string;
  server_version: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "include",
    ...init,
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(init?.headers ?? {})
    }
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => req<AuthIdentity>("/api/v1/auth/me"),
  authStatus: () => req<AuthStatusResponse>("/api/v1/auth/status"),
  register: (payload: { username: string; password: string; display_name?: string; admin_key?: string }) =>
    req<AuthIdentity>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  loginPassword: (username: string, password: string, totp_code?: string) =>
    req<AuthIdentity>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password, totp_code: totp_code || undefined })
    }),
  mySessions: () => req<SessionInfo[]>("/api/v1/auth/sessions"),
  revokeMySession: (prefix: string) =>
    req<{ ok: boolean }>(`/api/v1/auth/sessions/${encodeURIComponent(prefix)}`, { method: "DELETE" }),
  totpSetup: () =>
    req<{ secret: string; otpauth_uri: string }>("/api/v1/auth/2fa/setup", { method: "POST" }),
  totpEnable: (code: string) =>
    req<{ enabled: boolean; recovery_codes: string[] }>("/api/v1/auth/2fa/enable", {
      method: "POST",
      body: JSON.stringify({ code })
    }),
  totpDisable: (password: string, code: string) =>
    req<{ enabled: boolean }>("/api/v1/auth/2fa/disable", {
      method: "POST",
      body: JSON.stringify({ password, code })
    }),
  auditLog: (limit = 50) => req<AuditEventInfo[]>(`/api/v1/admin/audit-log?limit=${limit}`),
  changePassword: (current_password: string, new_password: string) =>
    req<{ ok: boolean }>("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password })
    }),
  users: () => req<UserInfo[]>("/api/v1/users"),
  createUser: (payload: {
    username: string;
    password: string;
    display_name?: string;
    role: "admin" | "read";
    tag_scope: string[];
  }) =>
    req<UserInfo>("/api/v1/users", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  patchUser: (userId: string, payload: { enabled?: boolean; role?: "admin" | "read"; password?: string }) =>
    req<UserInfo>(`/api/v1/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  deleteUser: (userId: string) =>
    req<{ ok: boolean }>(`/api/v1/users/${userId}`, { method: "DELETE" }),
  login: (api_key: string) =>
    req<AuthIdentity>("/api/v1/auth/session", {
      method: "POST",
      body: JSON.stringify({ api_key })
    }),
  logout: () => req<{ ok: boolean }>("/api/v1/auth/session", { method: "DELETE" }),
  stats: () => req<ArchiveStats>("/api/v1/stats"),
  accounts: () => req<AccountInfo[]>("/api/v1/accounts"),
  patchAccount: (
    accountId: string,
    payload: {
      display_name?: string;
      enabled?: boolean;
      sync_interval_seconds?: number | null;
      use_global_sync_interval?: boolean;
    }
  ) =>
    req<AccountInfo>(`/api/v1/accounts/${accountId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  reclassify: (parseRawHeaders = true) =>
    req<Record<string, number>>(`/api/v1/admin/reclassify?parse_raw_headers=${parseRawHeaders}`, {
      method: "POST"
    }),
  createBackup: () =>
    req<{ filename: string; path: string; byte_size: number; created_at: string }>("/api/v1/admin/backup", {
      method: "POST"
    }),
  patchMessageFlags: (
    messageId: string,
    payload: {
      in_inbox?: boolean;
      is_starred?: boolean;
      important_override?: number | null;
      clear_important_override?: boolean;
      spam_override?: number | null;
      clear_spam_override?: boolean;
    }
  ) =>
    req<Record<string, unknown>>(`/api/v1/messages/${messageId}/flags`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  bulkFlags: (payload: {
    message_ids?: string[];
    thread_ids?: string[];
    in_inbox?: boolean;
    is_starred?: boolean;
    important_override?: number;
    spam_override?: number;
  }) =>
    req<{ updated: number }>("/api/v1/messages/bulk-flags", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  deleteMessage: (messageId: string) =>
    req<{ deleted_messages: number; blobs_removed: number }>(`/api/v1/messages/${messageId}`, {
      method: "DELETE"
    }),
  bulkDelete: (payload: { message_ids?: string[]; thread_ids?: string[] }) =>
    req<{ deleted_messages: number; blobs_removed: number }>("/api/v1/messages/bulk-delete", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  startGmailOAuth: (accountId?: string, displayName?: string) => {
    const qs = new URLSearchParams();
    if (accountId) qs.set("account_id", accountId);
    if (displayName) qs.set("display_name", displayName);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<{ auth_url: string; state: string; redirect_uri: string; expires_in: number }>(
      `/api/v1/accounts/oauth/gmail/start${suffix}`,
      { method: "POST" }
    );
  },
  triggerSync: (includeBackfill = true) =>
    req<{ status: string }>(`/api/v1/sync/trigger?include_backfill=${includeBackfill}`, {
      method: "POST"
    }),
  reindex: () =>
    req<{ reindexed: number; missing_raw: number; rule_matches: number }>("/api/v1/admin/reindex", {
      method: "POST"
    }),
  messages: (params: {
    q?: string;
    folder?: MailFolder;
    category?: InboxCategory;
    account_id?: string;
    tag?: string;
    gmail_label?: string;
    language?: string;
    has_attachments?: boolean;
    exact_diacritics?: boolean;
    group_by_thread?: boolean;
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.folder) qs.set("folder", params.folder);
    if (params.category) qs.set("category", params.category);
    if (params.account_id) qs.set("account_id", params.account_id);
    if (params.tag) qs.set("tag", params.tag);
    if (params.gmail_label) qs.set("gmail_label", params.gmail_label);
    if (params.language) qs.set("language", params.language);
    if (params.has_attachments !== undefined) qs.set("has_attachments", String(params.has_attachments));
    if (params.exact_diacritics) qs.set("exact_diacritics", "true");
    if (params.group_by_thread) qs.set("group_by_thread", "true");
    qs.set("limit", String(params.limit ?? 30));
    qs.set("offset", String(params.offset ?? 0));
    return req<MessageListResponse>(`/api/v1/messages?${qs.toString()}`);
  },
  thread: (threadId: string) =>
    req<ThreadResponse>(`/api/v1/threads/${encodeURIComponent(threadId)}?body_format=markdown`),
  tags: () => req<TagSummary[]>("/api/v1/tags"),
  addTags: (messageId: string, tags: string[]) =>
    req<{ message_id: string; tags: string[] }>(`/api/v1/messages/${messageId}/tags`, {
      method: "POST",
      body: JSON.stringify({ tags })
    }),
  removeTag: (messageId: string, tag: string) =>
    req<{ message_id: string; tags: string[] }>(
      `/api/v1/messages/${messageId}/tags/${encodeURIComponent(tag)}`,
      { method: "DELETE" }
    ),
  rules: () => req<RuleInfo[]>("/api/v1/rules"),
  createRule: (payload: {
    name: string;
    description: string;
    enabled: boolean;
    priority: number;
    conditions: RuleConditions;
    actions: RuleActions;
  }) => req<RuleInfo>("/api/v1/rules", { method: "POST", body: JSON.stringify(payload) }),
  toggleRule: (ruleId: string, enabled: boolean) =>
    req<RuleInfo>(`/api/v1/rules/${ruleId}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled })
    }),
  deleteRule: (ruleId: string) =>
    req<{ ok: boolean }>(`/api/v1/rules/${ruleId}`, { method: "DELETE" }),
  rerunRules: () =>
    req<{ messages_scanned: number; rule_matches: number }>("/api/v1/rules/rerun", {
      method: "POST"
    }),
  apiKeys: () => req<ApiKeyInfo[]>("/api/v1/api-keys"),
  createApiKey: (payload: {
    name: string;
    role: "admin" | "read";
    account_scope: string[];
    tag_scope: string[];
    expires_in_days?: number;
  }) => req<ApiKeyCreated>("/api/v1/api-keys", { method: "POST", body: JSON.stringify(payload) }),
  revokeApiKey: (keyId: string) =>
    req<{ ok: boolean }>(`/api/v1/api-keys/${keyId}`, { method: "DELETE" }),
  logosCatalog: () => req<LogosCatalogResponse>("/api/v1/logos/catalog"),
  clearLogos: () => req<{ files_removed: number; rows_cleared: number }>("/api/v1/logos/clear", { method: "POST" }),
  setLogoCacheLocally: (cache_locally: boolean) =>
    req<{ cache_locally: boolean }>("/api/v1/settings/logos", {
      method: "PUT",
      body: JSON.stringify({ cache_locally })
    }),
  syncSettings: () => req<SyncSettingsResponse>("/api/v1/settings/sync"),
  saveSyncSettings: (interval_seconds: number) =>
    req<SyncSettingsResponse>("/api/v1/settings/sync", {
      method: "PUT",
      body: JSON.stringify({ interval_seconds })
    }),
  translatorSettings: () => req<TranslatorSettings>("/api/v1/settings/translator"),
  saveTranslatorSettings: (payload: {
    provider: "off" | "nllb" | "openai_compat" | "deepl" | "libretranslate";
    base_url: string;
    model: string;
    api_key?: string;
    clear_api_key?: boolean;
  }) =>
    req<TranslatorSettings>("/api/v1/settings/translator", {
      method: "PUT",
      body: JSON.stringify(payload)
    }),
  translateMessage: (messageId: string, targetLang: string, sourceLang = "auto", force = false) =>
    req<TranslationResponse>(`/api/v1/messages/${messageId}/translate`, {
      method: "POST",
      body: JSON.stringify({ target_lang: targetLang, source_lang: sourceLang, force })
    }),
  libreTranslateStatus: () => req<LibreTranslateStatus>("/api/v1/translator/libretranslate/status"),
  startLibreTranslate: (loadOnly?: string) =>
    req<LibreTranslateStatus>("/api/v1/translator/libretranslate/start", {
      method: "POST",
      body: JSON.stringify({ load_only: loadOnly, use_as_provider: true })
    }),
  stopLibreTranslate: () =>
    req<LibreTranslateStatus>("/api/v1/translator/libretranslate/stop", {
      method: "POST"
    }),
  nllbStatus: () => req<NLLBStatus>("/api/v1/translator/nllb/status"),
  startNllb: (variant = "600m-int8", device: "auto" | "cpu" | "cuda" = "auto") =>
    req<NLLBStatus>("/api/v1/translator/nllb/start", {
      method: "POST",
      body: JSON.stringify({ variant, device, use_as_provider: true })
    }),
  stopNllb: () => req<NLLBStatus>("/api/v1/translator/nllb/stop", { method: "POST" })
};

export interface NLLBStatus {
  env_ready: boolean;
  state: "not_installed" | "downloading" | "starting" | "running" | "stopped" | "error";
  active_variant: string;
  device: "auto" | "cpu" | "cuda";
  running_device: string | null;
  running_compute_type: string | null;
  cuda_available: boolean;
  cuda_device_count: number;
  cuda_note: string;
  variants: Record<string, { repo: string; label: string; downloaded: boolean }>;
  base_url: string;
  download_progress: number;
  download_file: string;
  last_error: string | null;
  recent_logs: string[];
}

export interface LibreTranslateStatus {
  installed: boolean;
  state: "not_installed" | "starting" | "running" | "stopped" | "error";
  managed_by_app: boolean;
  base_url: string;
  load_only: string;
  languages: string[];
  last_error: string | null;
  recent_logs: string[];
  uptime_seconds: number;
}

export interface TranslatorSettings {
  provider: "off" | "nllb" | "openai_compat" | "deepl" | "libretranslate";
  base_url: string;
  model: string;
  has_api_key: boolean;
  supported_langs: string[];
}

export interface TranslationResponse {
  message_id: string;
  target_lang: string;
  provider: string;
  translated_subject: string;
  translated_body: string;
  cached: boolean;
}

export interface BrandMeta {
  name: string;
  color: string;
  initials: string;
}

export interface LogosStats {
  bimi_cached: number;
  favicon_cached: number;
  misses_cached: number;
  total_bytes: number;
  cache_locally?: boolean;
}

export interface LogosCatalogResponse {
  brands: Record<string, BrandMeta>;
  cached: Record<string, { source: "bimi" | "favicon"; has_vmc: boolean }>;
  missing: string[];
  stats: LogosStats;
}

export interface SyncSettingsResponse {
  interval_seconds: number;
  min_interval_seconds: number;
  max_interval_seconds: number;
  recommended_fast_seconds: number;
}

export function subscribeEvents(onEvent: (type: string, data: Record<string, unknown>) => void): () => void {
  const es = new EventSource("/api/v1/events/stream", { withCredentials: true });
  const types = [
    "sync.started",
    "sync.completed",
    "sync.error",
    "account.authorized",
    "logo.ready",
    "message.created",
    "message.deleted",
    "message.tags_updated",
    "message.labels_updated",
    "rules.rerun",
    "archive.reindexed",
    "archive.reclassified"
  ];
  for (const t of types) {
    es.addEventListener(t, (ev) => {
      try {
        onEvent(t, JSON.parse((ev as MessageEvent).data));
      } catch {
        onEvent(t, {});
      }
    });
  }
  return () => es.close();
}
