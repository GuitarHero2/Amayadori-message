import { useEffect, useState } from "react";
import {
  X,
  RefreshCw,
  KeyRound,
  Plus,
  Trash2,
  Database,
  LogOut,
  Copy,
  ExternalLink,
  MailPlus,
  Sliders,
  Mail,
  HardDrive,
  Sparkles,
  Languages,
  Shield,
  Lock
} from "lucide-react";
import {
  AccountInfo,
  api,
  ApiKeyInfo,
  ArchiveStats,
  AuditEventInfo,
  AuthIdentity,
  LibreTranslateStatus,
  LogosStats,
  NLLBStatus,
  SessionInfo,
  TranslatorSettings,
  UserInfo
} from "../api/client";
import { UI_LANGUAGE_OPTIONS, UILang, UIStrings } from "../i18n";

type SettingsTab = "general" | "accounts" | "archive" | "api";

interface SettingsDrawerProps {
  open: boolean;
  strings: UIStrings;
  uiLang: UILang;
  onChangeLang: (lang: UILang) => void;
  autoLoadImages: boolean;
  onChangeAutoLoadImages: (val: boolean) => void;
  autoTranslateLang: UILang | "off";
  onChangeAutoTranslateLang: (val: UILang | "off") => void;
  translatorConfig: TranslatorSettings | null;
  onTranslatorSaved: (cfg: TranslatorSettings) => void;
  logosMode: "off" | "bimi" | "bimi_favicon";
  onChangeLogosMode: (mode: "off" | "bimi" | "bimi_favicon") => void;
  logoStats: LogosStats | null;
  onLogosCleared: () => void;
  stats: ArchiveStats | null;
  accounts: AccountInfo[];
  accountColorMap: Record<string, string>;
  identity: AuthIdentity | null;
  isAdmin: boolean;
  onClose: () => void;
  onSync: () => void;
  onReindexed: () => void;
  onLogout: () => void;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function SettingsDrawer({
  open,
  strings,
  uiLang,
  onChangeLang,
  autoLoadImages,
  onChangeAutoLoadImages,
  autoTranslateLang,
  onChangeAutoTranslateLang,
  translatorConfig,
  onTranslatorSaved,
  logosMode,
  onChangeLogosMode,
  logoStats,
  onLogosCleared,
  stats,
  accounts,
  accountColorMap,
  identity,
  isAdmin,
  onClose,
  onSync,
  onReindexed,
  onLogout
}: SettingsDrawerProps) {
  const [activeTab, setActiveTab] = useState<SettingsTab>("general");
  const [keys, setKeys] = useState<ApiKeyInfo[]>([]);
  const [keyName, setKeyName] = useState("");
  const [keyTags, setKeyTags] = useState("");
  const [createdSecret, setCreatedSecret] = useState<string | null>(null);
  const [usersList, setUsersList] = useState<UserInfo[]>([]);
  const [newUsername, setNewUsername] = useState("");
  const [newUserDisplay, setNewUserDisplay] = useState("");
  const [newUserPw, setNewUserPw] = useState("");
  const [newUserRole, setNewUserRole] = useState<"admin" | "read">("read");
  const [newUserTags, setNewUserTags] = useState("");
  const [userNotice, setUserNotice] = useState("");
  const [userError, setUserError] = useState("");
  const [curPw, setCurPw] = useState("");
  const [nextPw, setNextPw] = useState("");
  const [pwNotice, setPwNotice] = useState("");
  const [pwError, setPwError] = useState("");
  const [sessionsList, setSessionsList] = useState<SessionInfo[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventInfo[]>([]);
  const [totpEnabled, setTotpEnabled] = useState(false);
  const [totpSecret, setTotpSecret] = useState<string | null>(null);
  const [totpUri, setTotpUri] = useState<string | null>(null);
  const [totpCode, setTotpCode] = useState("");
  const [totpDisablePw, setTotpDisablePw] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [totpNotice, setTotpNotice] = useState("");
  const [totpError, setTotpError] = useState("");
  const [keyExpiresDays, setKeyExpiresDays] = useState<string>("");
  const [notice, setNotice] = useState("");
  const [logoNotice, setLogoNotice] = useState("");
  const [oauthUrl, setOauthUrl] = useState<string | null>(null);
  const [oauthError, setOauthError] = useState("");
  const [oauthNotice, setOauthNotice] = useState("");
  const [oauthBusy, setOauthBusy] = useState(false);

  // Translator form state
  const [trProvider, setTrProvider] = useState<"off" | "nllb" | "openai_compat" | "deepl" | "libretranslate">("off");
  const [trBaseUrl, setTrBaseUrl] = useState("");
  const [trModel, setTrModel] = useState("");
  const [trApiKey, setTrApiKey] = useState("");
  const [trNotice, setTrNotice] = useState("");
  const [trError, setTrError] = useState("");
  const [ltStatus, setLtStatus] = useState<LibreTranslateStatus | null>(null);
  const [ltLoadOnly, setLtLoadOnly] = useState("en,es,sv,ja");
  const [ltBusy, setLtBusy] = useState(false);
  const [nllbStatus, setNllbStatus] = useState<NLLBStatus | null>(null);
  const [nllbVariant, setNllbVariant] = useState<string>("600m-int8");
  const [nllbDevice, setNllbDevice] = useState<"auto" | "cpu" | "cuda">("auto");
  const [nllbBusy, setNllbBusy] = useState(false);
  const [syncInterval, setSyncInterval] = useState<number>(45);
  const [syncNotice, setSyncNotice] = useState("");
  const [accSyncDrafts, setAccSyncDrafts] = useState<Record<string, string>>({});
  const [accSyncNotice, setAccSyncNotice] = useState<Record<string, string>>({});
  const [cacheLocally, setCacheLocally] = useState<boolean>(true);

  async function refreshKeys() {
    if (identity?.auth_type === "user") {
      setSessionsList(await api.mySessions().catch(() => []));
    }
    if (!isAdmin) return;
    setKeys(await api.apiKeys());
    setUsersList(await api.users().catch(() => []));
    setAuditEvents(await api.auditLog(40).catch(() => []));
  }

  async function refreshLtStatus(initFields = false) {
    try {
      const st = await api.libreTranslateStatus();
      setLtStatus(st);
      if (initFields && st.load_only) setLtLoadOnly(st.load_only);
    } catch {
      /* ignore */
    }
  }

  async function refreshNllbStatus(initFields = false) {
    try {
      const st = await api.nllbStatus();
      setNllbStatus(st);
      if (initFields) {
        if (st.active_variant) setNllbVariant(st.active_variant);
        if (st.device) setNllbDevice(st.device);
      }
    } catch {
      /* ignore */
    }
  }

  // Only hydrate form state when the drawer opens — never overwrite user selections on SSE refreshes!
  useEffect(() => {
    if (open) {
      setCreatedSecret(null);
      setNotice("");
      setLogoNotice("");
      setOauthUrl(null);
      setOauthError("");
      setOauthNotice("");
      setTrNotice("");
      setTrError("");
      setTrApiKey("");
      if (translatorConfig) {
        setTrProvider(translatorConfig.provider);
        setTrBaseUrl(translatorConfig.base_url);
        setTrModel(translatorConfig.model);
      }
      refreshKeys().catch(() => {});
      refreshLtStatus(true).catch(() => {});
      refreshNllbStatus(true).catch(() => {});
      api
        .syncSettings()
        .then((s) => setSyncInterval(s.interval_seconds))
        .catch(() => {});
      if (logoStats && typeof logoStats.cache_locally === "boolean") {
        setCacheLocally(logoStats.cache_locally);
      }
      setSyncNotice("");
      setUserNotice("");
      setUserError("");
      setPwNotice("");
      setPwError("");
      setCurPw("");
      setNextPw("");
      setTotpEnabled(Boolean(identity?.totp_enabled));
      setTotpSecret(null);
      setTotpUri(null);
      setTotpCode("");
      setTotpDisablePw("");
      setRecoveryCodes([]);
      setTotpNotice("");
      setTotpError("");
      setAccSyncNotice({});
      const drafts: Record<string, string> = {};
      for (const a of accounts) {
        drafts[a.id] = a.sync_interval_seconds ? String(a.sync_interval_seconds) : "";
      }
      setAccSyncDrafts(drafts);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    if (ltStatus?.state !== "starting" && nllbStatus?.state !== "downloading" && nllbStatus?.state !== "starting") return;
    const t = window.setInterval(() => {
      if (ltStatus?.state === "starting") refreshLtStatus();
      if (nllbStatus?.state === "downloading" || nllbStatus?.state === "starting") refreshNllbStatus();
    }, 1800);
    return () => window.clearInterval(t);
  }, [open, ltStatus?.state, nllbStatus?.state]);

  async function saveTranslator(e: React.FormEvent) {
    e.preventDefault();
    setTrError("");
    setTrNotice("");
    try {
      const updated = await api.saveTranslatorSettings({
        provider: trProvider,
        base_url: trBaseUrl,
        model: trModel,
        api_key: trApiKey.trim() ? trApiKey.trim() : undefined
      });
      setTrApiKey("");
      onTranslatorSaved(updated);
      setTrNotice(strings.saved);
    } catch (err) {
      setTrError(err instanceof Error ? err.message : "Could not save translator settings.");
    }
  }

  async function launchGmailOAuth(accountId?: string) {
    setOauthBusy(true);
    setOauthError("");
    setOauthNotice("");
    setOauthUrl(null);
    try {
      const res = await api.startGmailOAuth(accountId);
      setOauthUrl(res.auth_url);
      window.open(res.auth_url, "_blank", "noopener,noreferrer");
      setOauthNotice(strings.oauthStartedNotice);
    } catch (err) {
      setOauthError(err instanceof Error ? err.message : strings.oauthStartError);
    } finally {
      setOauthBusy(false);
    }
  }

  if (!open) return null;

  async function handleCreateKey(e: React.FormEvent) {
    e.preventDefault();
    if (!keyName.trim()) return;
    const res = await api.createApiKey({
      name: keyName.trim(),
      role: "read",
      account_scope: [],
      tag_scope: keyTags
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      expires_in_days: keyExpiresDays ? Number(keyExpiresDays) : undefined
    });
    setCreatedSecret(res.secret_key);
    setKeyName("");
    setKeyTags("");
    setKeyExpiresDays("");
    refreshKeys();
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <header className="drawer-header">
          <div>
            <h2 className="drawer-title">{strings.settingsTitle}</h2>
            <p className="drawer-subtitle" style={{ marginTop: 4 }}>
              {strings.settingsSubtitle(stats?.server_version ?? "0.1.0")}
            </p>
          </div>
          <button className="btn-circle-sm" onClick={onClose} aria-label={strings.close}>
            <X size={16} />
          </button>
        </header>

        <nav className="tabs-bar" aria-label="Settings sections">
          <button
            className={`tab-pill ${activeTab === "general" ? "active" : ""}`}
            onClick={() => setActiveTab("general")}
          >
            <Sliders size={13} />
            {strings.tabGeneral}
          </button>
          <button
            className={`tab-pill ${activeTab === "accounts" ? "active" : ""}`}
            onClick={() => setActiveTab("accounts")}
          >
            <Mail size={13} />
            {strings.tabAccounts}
          </button>
          <button
            className={`tab-pill ${activeTab === "archive" ? "active" : ""}`}
            onClick={() => setActiveTab("archive")}
          >
            <HardDrive size={13} />
            {strings.tabArchive}
          </button>
          <button
            className={`tab-pill ${activeTab === "api" ? "active" : ""}`}
            onClick={() => setActiveTab("api")}
          >
            <KeyRound size={13} />
            {strings.tabApi}
          </button>
        </nav>

        <div className="drawer-body">
          {/* --- Tab 1: General (organized by Topics) --- */}
          {activeTab === "general" && (
            <>
              <section className="topic-section">
                <div className="topic-header">
                  <Languages size={13} />
                  <span>{strings.topicLanguage}</span>
                </div>

                <div className="setting-card">
                  <h3>{strings.interfaceLanguage}</h3>
                  <select
                    className="field-select"
                    value={uiLang}
                    onChange={(e) => onChangeLang(e.target.value as UILang)}
                  >
                    {UI_LANGUAGE_OPTIONS.map((opt) => (
                      <option key={opt.code} value={opt.code} style={{ color: "#131a2c" }}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="setting-card">
                  <h3>{strings.autoTranslateTitle}</h3>
                  <select
                    className="field-select"
                    value={autoTranslateLang}
                    onChange={(e) => onChangeAutoTranslateLang(e.target.value as UILang | "off")}
                  >
                    <option value="off" style={{ color: "#131a2c" }}>
                      {strings.autoTranslateOff}
                    </option>
                    {UI_LANGUAGE_OPTIONS.map((opt) => (
                      <option key={opt.code} value={opt.code} style={{ color: "#131a2c" }}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                {isAdmin && (
                  <form className="setting-card" onSubmit={saveTranslator} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <div>
                      <h3 style={{ marginBottom: 4 }}>{strings.translatorTitle}</h3>
                      <p className="drawer-subtitle" style={{ fontSize: "0.8rem" }}>
                        {strings.translatorDesc}
                      </p>
                    </div>

                    <div style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
                      {(
                        [
                          ["off", "Off"],
                          ["nllb", "NLLB-200 (Local)"],
                          ["libretranslate", "LibreTranslate"],
                          ["openai_compat", "Local LLM (OpenAI API)"],
                          ["deepl", "DeepL API"]
                        ] as const
                      ).map(([code, label]) => (
                        <button
                          key={code}
                          type="button"
                          className={`pill-chip ${trProvider === code ? "active" : ""}`}
                          onClick={() => {
                            setTrProvider(code);
                            if (code === "libretranslate" && !trBaseUrl) {
                              setTrBaseUrl(ltStatus?.base_url || "http://127.0.0.1:5000");
                            }
                            if (code === "nllb") {
                              setTrBaseUrl(nllbStatus?.base_url || "http://127.0.0.1:5051");
                              setTrModel(nllbVariant);
                            }
                          }}
                        >
                          {label}
                        </button>
                      ))}
                    </div>

                    {trProvider === "nllb" && (
                      <div
                        style={{
                          padding: "12px 14px",
                          borderRadius: 16,
                          background: "rgba(12, 18, 34, 0.45)",
                          border: "1px solid rgba(186, 214, 255, 0.14)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 10
                        }}
                      >
                        <div className="message-card-head" style={{ alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                          <span style={{ fontSize: "0.85rem", fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 8 }}>
                            <span
                              className={`sync-dot ${
                                nllbStatus?.state === "downloading" || nllbStatus?.state === "starting"
                                  ? "syncing"
                                  : nllbStatus?.state === "error" || nllbStatus?.state === "not_installed"
                                    ? "error"
                                    : ""
                              }`}
                            />
                            NLLB-200 Local ({nllbStatus?.state || "checking…"})
                          </span>
                          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                            {(() => {
                              const targetDownloaded = Boolean(nllbStatus?.variants?.[nllbVariant]?.downloaded);
                              const isSwitching =
                                nllbStatus?.state === "running" &&
                                (nllbStatus.device !== nllbDevice || nllbStatus.active_variant !== nllbVariant);
                              const canShowStart =
                                Boolean(nllbStatus?.env_ready) &&
                                nllbStatus?.state !== "downloading" &&
                                nllbStatus?.state !== "starting" &&
                                (nllbStatus?.state !== "running" || isSwitching);
                              return canShowStart ? (
                                <button
                                  type="button"
                                  className="btn-pill-glass"
                                  disabled={nllbBusy}
                                  onClick={async () => {
                                    setNllbBusy(true);
                                    setTrError("");
                                    try {
                                      const st = await api.startNllb(nllbVariant, nllbDevice);
                                      setNllbStatus(st);
                                      const cfg = await api.translatorSettings();
                                      onTranslatorSaved(cfg);
                                    } catch (err) {
                                      setTrError(err instanceof Error ? err.message : "Failed to start NLLB-200");
                                    } finally {
                                      setNllbBusy(false);
                                    }
                                  }}
                                >
                                  {isSwitching
                                    ? "Switch & Restart"
                                    : targetDownloaded
                                      ? "Start NLLB-200"
                                      : "Download & Start"}
                                </button>
                              ) : null;
                            })()}
                            {(nllbStatus?.state === "running" || nllbStatus?.state === "starting") && (
                              <button
                                type="button"
                                className="btn-pill-glass danger"
                                disabled={nllbBusy}
                                onClick={async () => {
                                  setNllbBusy(true);
                                  try {
                                    setNllbStatus(await api.stopNllb());
                                  } finally {
                                    setNllbBusy(false);
                                  }
                                }}
                              >
                                Stop
                              </button>
                            )}
                          </div>
                        </div>

                        <p className="drawer-subtitle" style={{ fontSize: "0.78rem" }}>
                          Local 200-language INT8 model (CTranslate2).
                        </p>

                        <div style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
                          {[
                            ["600m-int8", "600M INT8 (~600 MB)"],
                            ["1.3b-int8", "1.3B INT8 (~1.3 GB)"]
                          ].map(([code, label]) => {
                            const dl = nllbStatus?.variants?.[code]?.downloaded;
                            return (
                              <button
                                key={code}
                                type="button"
                                className={`pill-chip ${nllbVariant === code ? "active" : ""}`}
                                onClick={() => {
                                  setNllbVariant(code);
                                  setTrModel(code);
                                }}
                              >
                                {label} {dl ? "✓" : ""}
                              </button>
                            );
                          })}
                        </div>

                        <div style={{ display: "flex", gap: 7, flexWrap: "wrap", alignItems: "center" }}>
                          <span style={{ fontSize: "0.75rem", color: "var(--ink-muted)" }}>Device:</span>
                          {(
                            [
                              ["auto", "Auto"],
                              ["cpu", "CPU (INT8)"],
                              ["cuda", nllbStatus?.cuda_available ? "GPU (CUDA / ROCm)" : "GPU (CUDA / ROCm fallback)"]
                            ] as const
                          ).map(([code, label]) => (
                            <button
                              key={code}
                              type="button"
                              className={`pill-chip ${nllbDevice === code ? "active" : ""}`}
                              style={{ padding: "4px 11px", fontSize: "0.74rem" }}
                              onClick={() => setNllbDevice(code)}
                            >
                              {label}
                            </button>
                          ))}
                          {nllbStatus?.running_device && (
                            <span className="badge">
                              {nllbStatus.running_device} / {nllbStatus.running_compute_type}
                            </span>
                          )}
                        </div>
                        {nllbStatus?.cuda_note && (
                          <div style={{ fontSize: "0.73rem", color: "var(--ink-muted)" }}>
                            {nllbStatus.cuda_note}
                          </div>
                        )}

                        {nllbStatus?.state === "downloading" && (
                          <div>
                            <div style={{ fontSize: "0.76rem", color: "var(--ink-secondary)" }}>
                              Downloading {nllbStatus.download_file || "model"}… {nllbStatus.download_progress}%
                            </div>
                            <div className="progress-track">
                              <div className="progress-fill syncing" style={{ width: `${Math.max(4, nllbStatus.download_progress)}%` }} />
                            </div>
                          </div>
                        )}

                        {nllbStatus?.last_error && <p className="error-text">{nllbStatus.last_error}</p>}
                      </div>
                    )}

                    {trProvider === "libretranslate" && (
                      <div
                        style={{
                          padding: "12px 14px",
                          borderRadius: 16,
                          background: "rgba(12, 18, 34, 0.45)",
                          border: "1px solid rgba(186, 214, 255, 0.14)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 10
                        }}
                      >
                        <div className="message-card-head" style={{ alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                          <span style={{ fontSize: "0.85rem", fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 8 }}>
                            <span
                              className={`sync-dot ${
                                ltStatus?.state === "starting"
                                  ? "syncing"
                                  : ltStatus?.state === "error" || ltStatus?.state === "not_installed"
                                    ? "error"
                                    : ""
                              }`}
                            />
                            Local LibreTranslate ({ltStatus?.state || "checking…"})
                          </span>
                          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                            {ltStatus?.installed && ltStatus.state !== "running" && ltStatus.state !== "starting" && (
                              <button
                                type="button"
                                className="btn-pill-glass"
                                disabled={ltBusy}
                                onClick={async () => {
                                  setLtBusy(true);
                                  setTrError("");
                                  try {
                                    const st = await api.startLibreTranslate(ltLoadOnly);
                                    setLtStatus(st);
                                    setTrBaseUrl(st.base_url);
                                    const cfg = await api.translatorSettings();
                                    onTranslatorSaved(cfg);
                                  } catch (err) {
                                    setTrError(err instanceof Error ? err.message : "Failed to start LibreTranslate");
                                  } finally {
                                    setLtBusy(false);
                                  }
                                }}
                              >
                                Start local server
                              </button>
                            )}
                            {ltStatus?.managed_by_app && (ltStatus.state === "running" || ltStatus.state === "starting") && (
                              <button
                                type="button"
                                className="btn-pill-glass danger"
                                disabled={ltBusy}
                                onClick={async () => {
                                  setLtBusy(true);
                                  try {
                                    setLtStatus(await api.stopLibreTranslate());
                                  } finally {
                                    setLtBusy(false);
                                  }
                                }}
                              >
                                Stop
                              </button>
                            )}
                          </div>
                        </div>

                        {ltStatus && !ltStatus.installed && (
                          <p className="drawer-subtitle" style={{ fontSize: "0.78rem" }}>
                            Not installed yet. Run <code>.\scripts\setup_libretranslate.ps1</code> to install the isolated local sidecar.
                          </p>
                        )}

                        {ltStatus?.installed && (
                          <div className="field-group">
                            <label className="field-label">Languages to load</label>
                            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                              {(() => {
                                const selected = new Set(
                                  ltLoadOnly
                                    .split(",")
                                    .map((s) => s.trim().toLowerCase())
                                    .filter(Boolean)
                                );
                                const baseCatalog: Array<[string, string]> = [
                                  ["en", "EN"], ["es", "ES"], ["sv", "SV"], ["ja", "JA"],
                                  ["fr", "FR"], ["de", "DE"], ["it", "IT"], ["pt", "PT"],
                                  ["ko", "KO"], ["zh", "ZH"], ["nl", "NL"], ["pl", "PL"],
                                  ["ru", "RU"], ["ar", "AR"], ["tr", "TR"], ["da", "DA"],
                                  ["fi", "FI"], ["nb", "NB"]
                                ];
                                const seen = new Set(baseCatalog.map(([c]) => c));
                                for (const c of ltStatus.languages || []) {
                                  const lc = c.toLowerCase();
                                  if (!seen.has(lc)) {
                                    seen.add(lc);
                                    baseCatalog.push([lc, lc.toUpperCase()]);
                                  }
                                }
                                return baseCatalog.map(([code, lbl]) => {
                                  const active = selected.has(code);
                                  return (
                                    <button
                                      key={code}
                                      type="button"
                                      className={`pill-chip ${active ? "active" : ""}`}
                                      style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                                      onClick={() => {
                                        const next = new Set(selected);
                                        if (next.has(code) && next.size > 1) {
                                          next.delete(code);
                                        } else {
                                          next.add(code);
                                        }
                                        setLtLoadOnly(Array.from(next).join(","));
                                      }}
                                    >
                                      {lbl}
                                    </button>
                                  );
                                });
                              })()}
                            </div>
                          </div>
                        )}

                        {ltStatus?.state === "starting" && ltStatus.recent_logs.length > 0 && (
                          <div className="mono-box" style={{ fontSize: "0.72rem" }}>
                            {ltStatus.recent_logs[ltStatus.recent_logs.length - 1]}
                          </div>
                        )}

                        {ltStatus?.last_error && <p className="error-text">{ltStatus.last_error}</p>}
                      </div>
                    )}

                    {trProvider !== "off" && trProvider !== "nllb" && (
                      <div className="form-grid-2">
                        {(trProvider === "openai_compat" || trProvider === "libretranslate") && (
                          <div className="field-group">
                            <label className="field-label">Base URL</label>
                            <input
                              className="field-input"
                              value={trBaseUrl}
                              onChange={(e) => setTrBaseUrl(e.target.value)}
                              placeholder={
                                trProvider === "openai_compat"
                                  ? "http://localhost:8888/v1"
                                  : "http://127.0.0.1:5000"
                              }
                            />
                          </div>
                        )}
                        {trProvider === "openai_compat" && (
                          <div className="field-group">
                            <label className="field-label">Model</label>
                            <input
                              className="field-input"
                              value={trModel}
                              onChange={(e) => setTrModel(e.target.value)}
                              placeholder="unsloth/... or llama3"
                            />
                          </div>
                        )}
                        <div className="field-group">
                          <label className="field-label">
                            API Key {translatorConfig?.has_api_key ? "(saved — leave blank to keep)" : "(optional for local)"}
                          </label>
                          <input
                            type="password"
                            className="field-input"
                            value={trApiKey}
                            onChange={(e) => setTrApiKey(e.target.value)}
                            placeholder={trProvider === "deepl" ? "xxxx-xxxx:fx" : "sk-…"}
                          />
                        </div>
                      </div>
                    )}

                    <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                      <button type="submit" className="btn-pill-glass">
                        {strings.saveSettings}
                      </button>
                      {trNotice && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{trNotice}</span>}
                      {trError && <span className="error-text">{trError}</span>}
                    </div>
                  </form>
                )}
              </section>

              <section className="topic-section">
                <div className="topic-header">
                  <Shield size={13} />
                  <span>{strings.topicReadingPrivacy}</span>
                </div>
                <div className="setting-card">
                  <h3>{strings.htmlImagesTitle}</h3>
                  <p className="drawer-subtitle" style={{ fontSize: "0.82rem", marginBottom: 12 }}>
                    {strings.htmlImagesDesc}
                  </p>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <button
                      className={`pill-chip ${!autoLoadImages ? "active" : ""}`}
                      onClick={() => onChangeAutoLoadImages(false)}
                    >
                      {strings.blockTrackers}
                    </button>
                    <button
                      className={`pill-chip ${autoLoadImages ? "active" : ""}`}
                      onClick={() => onChangeAutoLoadImages(true)}
                    >
                      {strings.autoLoadImages}
                    </button>
                  </div>
                </div>
              </section>

              <section className="topic-section">
                <div className="topic-header">
                  <Lock size={13} />
                  <span>{strings.topicSession}</span>
                </div>
                <div>
                  <button className="btn-pill-glass" onClick={onLogout}>
                    <LogOut size={13} />
                    {strings.signOut}
                  </button>
                </div>
              </section>
            </>
          )}

          {/* --- Tab 2: Accounts (organized by Topics) --- */}
          {activeTab === "accounts" && (
            <>
            <section className="topic-section">
              <div className="topic-header">
                <Mail size={13} />
                <span>{strings.topicMailboxes}</span>
              </div>
              <div className="setting-card">
                <div className="message-card-head" style={{ flexWrap: "wrap", gap: 8 }}>
                  <h3>{strings.connectedAccounts}</h3>
                  {isAdmin && (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <button className="btn-pill-glass" disabled={oauthBusy} onClick={() => launchGmailOAuth()}>
                        <MailPlus size={13} />
                        {strings.addGmail}
                      </button>
                      <button className="btn-pill-glass" onClick={onSync}>
                        <RefreshCw size={13} />
                        {stats?.sync_running ? strings.syncing : strings.syncNow}
                      </button>
                    </div>
                  )}
                </div>
                {oauthError && (
                  <p className="error-text" style={{ margin: "8px 0 0" }}>
                    {oauthError}
                  </p>
                )}
                {oauthNotice && (
                  <p style={{ margin: "8px 0 0", fontSize: "0.82rem", color: "var(--accent-mint)" }}>
                    {oauthNotice}
                  </p>
                )}
                {oauthUrl && (
                  <div style={{ marginTop: 10, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <a className="btn-pill-glass" href={oauthUrl} target="_blank" rel="noopener noreferrer">
                      <ExternalLink size={12} />
                      {strings.openGoogleSignIn}
                    </a>
                    <span style={{ fontSize: "0.78rem", color: "var(--ink-secondary)" }}>
                      {strings.popupBlockedHint}
                    </span>
                  </div>
                )}
                {accounts.length === 0 ? (
                  <p className="drawer-subtitle" style={{ marginTop: 10 }}>
                    {strings.noAccountsYet}
                  </p>
                ) : (
                  (() => {
                    const totalAccMsgs = accounts.reduce((s, a) => s + (a.synced_count || 0), 0);
                    return accounts.map((acc) => {
                      const sharePct =
                        totalAccMsgs > 0
                          ? Math.round((acc.synced_count / totalAccMsgs) * 1000) / 10
                          : 0;
                      const pct = acc.backfill_done
                        ? sharePct
                        : acc.total_messages_estimate && acc.total_messages_estimate > 0
                          ? Math.min(100, Math.round((acc.synced_count / acc.total_messages_estimate) * 100))
                          : 0;
                      const accColor = accountColorMap[acc.id] || "#7ec4ff";
                      const isSyncing = acc.last_sync_status === "syncing" || Boolean(stats?.sync_running);
                      const draftVal = accSyncDrafts[acc.id] ?? (acc.sync_interval_seconds ? String(acc.sync_interval_seconds) : "");
                      return (
                        <div key={acc.id} style={{ marginTop: 14, paddingBottom: 12, borderBottom: "1px solid var(--border-soft)" }}>
                          <div className="message-card-head" style={{ alignItems: "center" }}>
                            <span style={{ fontSize: "0.9rem", fontWeight: 500, display: "inline-flex", alignItems: "center", gap: 8 }}>
                              <span className="account-dot" style={{ background: accColor }} />
                              {acc.email}
                            </span>
                            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                              {isAdmin && (
                                <button
                                  className={`btn-pill-glass ${acc.last_sync_status === "error" ? "danger" : ""}`}
                                  style={{ padding: "4px 11px", fontSize: "0.74rem" }}
                                  disabled={oauthBusy}
                                  onClick={() => launchGmailOAuth(acc.id)}
                                >
                                  {strings.reauthorize}
                                </button>
                              )}
                              <span className="badge" title={acc.backfill_done ? strings.shareOfArchive(sharePct) : undefined}>
                                <span className={`sync-dot ${isSyncing ? "syncing" : acc.last_sync_status}`} />
                                {acc.backfill_done
                                  ? `${acc.synced_count.toLocaleString()}${accounts.length > 1 ? ` · ${sharePct}%` : ""}`
                                  : `${acc.synced_count.toLocaleString()}${acc.total_messages_estimate ? ` / ${acc.total_messages_estimate.toLocaleString()}` : ""}`}
                              </span>
                            </div>
                          </div>
                          <div className="progress-track">
                            <div
                              className={`progress-fill ${!acc.backfill_done && isSyncing ? "syncing" : ""}`}
                              style={{ width: `${Math.max(acc.synced_count > 0 ? 3 : 0, pct)}%` }}
                            />
                          </div>
                          {isAdmin && (
                            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", marginTop: 8 }}>
                              <span style={{ fontSize: "0.73rem", color: "var(--ink-muted)" }}>Sync:</span>
                              <button
                                type="button"
                                className={`pill-chip ${!draftVal ? "active" : ""}`}
                                style={{ padding: "3px 9px", fontSize: "0.71rem" }}
                                onClick={async () => {
                                  setAccSyncDrafts((p) => ({ ...p, [acc.id]: "" }));
                                  await api.patchAccount(acc.id, { use_global_sync_interval: true });
                                  setAccSyncNotice((p) => ({ ...p, [acc.id]: strings.useGlobalSync }));
                                  onReindexed();
                                }}
                              >
                                {strings.useGlobalSync} ({syncInterval}s)
                              </button>
                              {[15, 45, 120, 300, 900].map((sec) => (
                                <button
                                  key={sec}
                                  type="button"
                                  className={`pill-chip ${draftVal === String(sec) ? "active" : ""}`}
                                  style={{ padding: "3px 9px", fontSize: "0.71rem" }}
                                  onClick={async () => {
                                    setAccSyncDrafts((p) => ({ ...p, [acc.id]: String(sec) }));
                                    await api.patchAccount(acc.id, { sync_interval_seconds: sec });
                                    setAccSyncNotice((p) => ({ ...p, [acc.id]: `${strings.saved} (${sec}s)` }));
                                    onReindexed();
                                  }}
                                >
                                  {sec < 60 ? `${sec}s` : `${sec / 60}m`}
                                </button>
                              ))}
                              <input
                                type="number"
                                min={10}
                                max={3600}
                                placeholder={`${syncInterval}s`}
                                className="field-input"
                                style={{ width: 78, padding: "4px 8px", fontSize: "0.75rem" }}
                                value={draftVal}
                                onChange={(e) => setAccSyncDrafts((p) => ({ ...p, [acc.id]: e.target.value }))}
                              />
                              <button
                                type="button"
                                className="btn-pill-glass"
                                style={{ padding: "3px 10px", fontSize: "0.72rem" }}
                                onClick={async () => {
                                  const n = Number(draftVal);
                                  if (!draftVal.trim()) {
                                    await api.patchAccount(acc.id, { use_global_sync_interval: true });
                                    setAccSyncNotice((p) => ({ ...p, [acc.id]: strings.useGlobalSync }));
                                  } else if (Number.isFinite(n)) {
                                    const updated = await api.patchAccount(acc.id, { sync_interval_seconds: n });
                                    setAccSyncDrafts((p) => ({ ...p, [acc.id]: String(updated.sync_interval_seconds ?? "") }));
                                    setAccSyncNotice((p) => ({ ...p, [acc.id]: `${strings.saved} (${updated.sync_interval_seconds}s)` }));
                                  }
                                  onReindexed();
                                }}
                              >
                                {strings.saveSettings}
                              </button>
                              {accSyncNotice[acc.id] && (
                                <span style={{ fontSize: "0.74rem", color: "var(--accent-mint)" }}>
                                  {accSyncNotice[acc.id]}
                                </span>
                              )}
                            </div>
                          )}
                          {acc.last_error && (
                            <p className="error-text" style={{ marginTop: 6 }}>
                              {acc.last_error}
                            </p>
                          )}
                        </div>
                      );
                    });
                  })()
                )}
              </div>
            </section>

            {isAdmin && (
              <section className="topic-section">
                <div className="topic-header">
                  <RefreshCw size={13} />
                  <span>Sync Schedule</span>
                </div>
                <div className="setting-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  <p className="drawer-subtitle" style={{ fontSize: "0.8rem" }}>
                    Default check interval (recommended: 15–30s).
                  </p>
                  <div style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
                    {[
                      [15, "15s"],
                      [30, "30s"],
                      [45, "45s"],
                      [120, "2m"],
                      [300, "5m"]
                    ].map(([sec, lbl]) => (
                      <button
                        key={sec}
                        type="button"
                        className={`pill-chip ${syncInterval === sec ? "active" : ""}`}
                        onClick={async () => {
                          setSyncInterval(Number(sec));
                          const saved = await api.saveSyncSettings(Number(sec));
                          setSyncInterval(saved.interval_seconds);
                          setSyncNotice(`${strings.saved} (${saved.interval_seconds}s)`);
                        }}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <input
                      type="number"
                      min={10}
                      max={3600}
                      className="field-input"
                      style={{ width: 110 }}
                      value={syncInterval}
                      onChange={(e) => setSyncInterval(Number(e.target.value))}
                    />
                    <span style={{ fontSize: "0.8rem", color: "var(--ink-muted)" }}>seconds (10–3600)</span>
                    <button
                      type="button"
                      className="btn-pill-glass"
                      onClick={async () => {
                        const saved = await api.saveSyncSettings(syncInterval);
                        setSyncInterval(saved.interval_seconds);
                        setSyncNotice(`${strings.saved} (${saved.interval_seconds}s)`);
                      }}
                    >
                      {strings.saveSettings}
                    </button>
                    {syncNotice && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{syncNotice}</span>}
                  </div>
                </div>
              </section>
            )}
            </>
          )}

          {/* --- Tab 3: Archive & Logos (organized by Topics) --- */}
          {activeTab === "archive" && (
            <>
              <section className="topic-section">
                <div className="topic-header">
                  <Sparkles size={13} />
                  <span>{strings.topicBranding}</span>
                </div>
                <div className="setting-card">
                  <h3>{strings.senderLogosTitle}</h3>
                  <p className="drawer-subtitle" style={{ fontSize: "0.82rem", marginBottom: 12 }}>
                    {strings.senderLogosDesc}
                  </p>
                  <div style={{ marginBottom: 12 }}>
                    <select
                      className="field-select"
                      value={logosMode}
                      onChange={(e) => onChangeLogosMode(e.target.value as "off" | "bimi" | "bimi_favicon")}
                    >
                      <option value="bimi_favicon" style={{ color: "#131a2c" }}>
                        {strings.enableFavicons}
                      </option>
                      <option value="bimi" style={{ color: "#131a2c" }}>
                        {strings.enableLogos}
                      </option>
                      <option value="off" style={{ color: "#131a2c" }}>
                        {strings.monogramOnly}
                      </option>
                    </select>
                  </div>
                  {isAdmin && (
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
                      <button
                        type="button"
                        className={`pill-chip ${cacheLocally ? "active" : ""}`}
                        onClick={async () => {
                          const next = !cacheLocally;
                          setCacheLocally(next);
                          await api.setLogoCacheLocally(next);
                          setLogoNotice(next ? "Saving BIMI logos locally (ON)." : "Local logo fetching paused (OFF).");
                        }}
                      >
                        {cacheLocally ? "Save logos locally: ON" : "Save logos locally: OFF"}
                      </button>
                    </div>
                  )}
                  {logoStats && (
                    <p className="drawer-subtitle" style={{ fontSize: "0.78rem", marginBottom: 10 }}>
                      {strings.logoCacheStats(
                        logoStats.bimi_cached,
                        logoStats.favicon_cached,
                        formatSize(logoStats.total_bytes)
                      )}
                    </p>
                  )}
                  {isAdmin && (
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <button
                        className="btn-pill-glass"
                        onClick={async () => {
                          const res = await api.clearLogos();
                          setLogoNotice(strings.logoCacheCleared(res.files_removed));
                          onLogosCleared();
                        }}
                      >
                        <Trash2 size={13} />
                        {strings.clearLogoCache}
                      </button>
                      {logoNotice && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{logoNotice}</span>}
                    </div>
                  )}
                </div>
              </section>

              {stats && (
                <section className="topic-section">
                  <div className="topic-header">
                    <Database size={13} />
                    <span>{strings.topicStorage}</span>
                  </div>
                  <div className="setting-card">
                    <h3>{strings.archiveStorage}</h3>
                    <p className="drawer-subtitle" style={{ marginBottom: 12 }}>
                      {strings.storageSummary(
                        stats.total_messages,
                        stats.total_threads,
                        stats.total_attachments,
                        formatSize(stats.raw_bytes_compressed),
                        formatSize(stats.raw_bytes_original)
                      )}
                    </p>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                      {isAdmin && (
                        <>
                          <button
                            className="btn-pill-glass"
                            onClick={async () => {
                              const r = await api.reindex();
                              setNotice(strings.reindexedNotice(r.reindexed, r.rule_matches));
                              onReindexed();
                            }}
                          >
                            <Database size={13} />
                            {strings.reindexArchive}
                          </button>
                          <button
                            className="btn-pill-glass"
                            onClick={async () => {
                              const r = await api.reclassify(true);
                              setNotice(strings.reclassifiedNotice(r.scanned ?? 0, r.spam ?? 0, r.purchases ?? 0));
                              onReindexed();
                            }}
                          >
                            <Sparkles size={13} />
                            {strings.reclassifyFolders}
                          </button>
                          <button
                            className="btn-pill-glass"
                            onClick={async () => {
                              const r = await api.createBackup();
                              setNotice(`Backup: ${r.filename} (${formatSize(r.byte_size)})`);
                            }}
                          >
                            <HardDrive size={13} />
                            Backup DB
                          </button>
                        </>
                      )}
                      {notice && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{notice}</span>}
                    </div>
                  </div>
                </section>
              )}
            </>
          )}

          {/* --- Tab 4: API & Keys (organized by Topics) --- */}
          {activeTab === "api" && (
            <>
              <section className="topic-section">
                <div className="topic-header">
                  <HardDrive size={13} />
                  <span>{strings.topicEndpoints}</span>
                </div>
                <div className="setting-card">
                  <h3>{strings.endpointsTitle}</h3>
                  <div className="mono-box" style={{ marginBottom: 8 }}>
                    REST OpenAPI: {window.location.origin}/docs
                  </div>
                  <div className="mono-box" style={{ marginBottom: 8 }}>
                    SSE Events: {window.location.origin}/api/v1/events/stream
                  </div>
                  <div className="mono-box">
                    MCP JSON-RPC: {window.location.origin}/mcp
                  </div>
                </div>
              </section>

              {identity?.auth_type === "user" && (
                <section className="topic-section">
                  <div className="topic-header">
                    <Lock size={13} />
                    <span>Account ({identity.username || identity.name})</span>
                  </div>
                  <form
                    className="setting-card"
                    style={{ display: "flex", flexDirection: "column", gap: 10 }}
                    onSubmit={async (e) => {
                      e.preventDefault();
                      setPwNotice("");
                      setPwError("");
                      try {
                        await api.changePassword(curPw, nextPw);
                        setCurPw("");
                        setNextPw("");
                        setPwNotice("Password updated (other sessions revoked).");
                      } catch (err) {
                        setPwError(err instanceof Error ? err.message : "Could not change password.");
                      }
                    }}
                  >
                    <h3>Change password</h3>
                    <div className="form-grid-2">
                      <input
                        type="password"
                        className="field-input"
                        placeholder="Current password"
                        value={curPw}
                        onChange={(e) => setCurPw(e.target.value)}
                        required
                      />
                      <input
                        type="password"
                        className="field-input"
                        placeholder="New password (min 8 chars)"
                        value={nextPw}
                        onChange={(e) => setNextPw(e.target.value)}
                        required
                      />
                    </div>
                    <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                      <button type="submit" className="btn-pill-glass" disabled={!curPw || nextPw.length < 8}>
                        Update password
                      </button>
                      {pwNotice && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{pwNotice}</span>}
                      {pwError && <span className="error-text">{pwError}</span>}
                    </div>
                  </form>

                  <div className="setting-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    <div className="message-card-head" style={{ alignItems: "center" }}>
                      <h3 style={{ margin: 0 }}>Two-factor authentication (TOTP)</h3>
                      <span className="badge">{totpEnabled ? "Enabled" : "Off"}</span>
                    </div>
                    {!totpEnabled && !totpSecret && (
                      <div>
                        <button
                          type="button"
                          className="btn-pill-glass"
                          onClick={async () => {
                            setTotpError("");
                            setTotpNotice("");
                            const res = await api.totpSetup();
                            setTotpSecret(res.secret);
                            setTotpUri(res.otpauth_uri);
                          }}
                        >
                          <Shield size={13} /> Enable 2FA
                        </button>
                      </div>
                    )}
                    {!totpEnabled && totpSecret && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        <div className="mono-box">Secret: {totpSecret}</div>
                        {totpUri && (
                          <div className="mono-box" style={{ fontSize: "0.72rem" }}>
                            {totpUri}
                          </div>
                        )}
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                          <input
                            className="field-input"
                            style={{ width: 170 }}
                            placeholder="6-digit code"
                            value={totpCode}
                            onChange={(e) => setTotpCode(e.target.value)}
                          />
                          <button
                            type="button"
                            className="btn-pill-glass"
                            onClick={async () => {
                              setTotpError("");
                              try {
                                const res = await api.totpEnable(totpCode.trim());
                                setTotpEnabled(true);
                                setTotpSecret(null);
                                setTotpUri(null);
                                setTotpCode("");
                                setRecoveryCodes(res.recovery_codes);
                                setTotpNotice("2FA enabled. Save your recovery codes!");
                              } catch (err) {
                                setTotpError(err instanceof Error ? err.message : "Invalid code.");
                              }
                            }}
                          >
                            Verify & Enable
                          </button>
                        </div>
                      </div>
                    )}
                    {recoveryCodes.length > 0 && (
                      <div className="mono-box" style={{ fontSize: "0.76rem" }}>
                        Recovery codes (shown once): {recoveryCodes.join("  ")}
                      </div>
                    )}
                    {totpEnabled && (
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                        <input
                          type="password"
                          className="field-input"
                          style={{ width: 160 }}
                          placeholder="Password"
                          value={totpDisablePw}
                          onChange={(e) => setTotpDisablePw(e.target.value)}
                        />
                        <input
                          className="field-input"
                          style={{ width: 160 }}
                          placeholder="6-digit / recovery code"
                          value={totpCode}
                          onChange={(e) => setTotpCode(e.target.value)}
                        />
                        <button
                          type="button"
                          className="btn-pill-glass danger"
                          onClick={async () => {
                            setTotpError("");
                            try {
                              await api.totpDisable(totpDisablePw, totpCode.trim());
                              setTotpEnabled(false);
                              setTotpDisablePw("");
                              setTotpCode("");
                              setRecoveryCodes([]);
                              setTotpNotice("2FA disabled.");
                            } catch (err) {
                              setTotpError(err instanceof Error ? err.message : "Could not disable 2FA.");
                            }
                          }}
                        >
                          Disable 2FA
                        </button>
                      </div>
                    )}
                    {totpNotice && <span style={{ fontSize: "0.8rem", color: "var(--accent-mint)" }}>{totpNotice}</span>}
                    {totpError && <span className="error-text">{totpError}</span>}
                  </div>

                  {sessionsList.length > 0 && (
                    <div className="setting-card">
                      <h3>Active sessions</h3>
                      {sessionsList.map((sess) => (
                        <div key={sess.token_prefix} className="message-card-head" style={{ padding: "7px 0", borderTop: "1px solid var(--border-soft)", alignItems: "center" }}>
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontSize: "0.82rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                              {sess.user_agent || "Browser session"}{" "}
                              {sess.is_current && <span className="badge badge-tag">current</span>}
                            </div>
                            <div style={{ fontSize: "0.72rem", color: "var(--ink-muted)" }}>
                              Last seen {new Date(sess.last_seen_at).toLocaleString()}
                            </div>
                          </div>
                          {!sess.is_current && (
                            <button
                              type="button"
                              className="btn-pill-glass danger"
                              style={{ padding: "4px 10px", fontSize: "0.72rem" }}
                              onClick={async () => {
                                await api.revokeMySession(sess.token_prefix);
                                refreshKeys().catch(() => {});
                              }}
                            >
                              {strings.revoke}
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )}

              {isAdmin && (
                <section className="topic-section">
                  <div className="topic-header">
                    <Shield size={13} />
                    <span>User Accounts</span>
                  </div>
                  <div className="setting-card">
                    <form
                      style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 14 }}
                      onSubmit={async (e) => {
                        e.preventDefault();
                        setUserNotice("");
                        setUserError("");
                        try {
                          await api.createUser({
                            username: newUsername.trim(),
                            password: newUserPw,
                            display_name: newUserDisplay.trim() || undefined,
                            role: newUserRole,
                            tag_scope: newUserTags
                              .split(",")
                              .map((s) => s.trim())
                              .filter(Boolean)
                          });
                          setNewUsername("");
                          setNewUserDisplay("");
                          setNewUserPw("");
                          setNewUserTags("");
                          setUserNotice("User created.");
                          refreshKeys().catch(() => {});
                        } catch (err) {
                          setUserError(err instanceof Error ? err.message : "Could not create user.");
                        }
                      }}
                    >
                      <div className="form-grid-2">
                        <input
                          className="field-input"
                          placeholder="Username (3-32 chars)"
                          value={newUsername}
                          onChange={(e) => setNewUsername(e.target.value)}
                          required
                        />
                        <input
                          className="field-input"
                          placeholder="Display name (optional)"
                          value={newUserDisplay}
                          onChange={(e) => setNewUserDisplay(e.target.value)}
                        />
                      </div>
                      <div className="form-grid-2">
                        <input
                          type="password"
                          className="field-input"
                          placeholder="Password (min 8 chars)"
                          value={newUserPw}
                          onChange={(e) => setNewUserPw(e.target.value)}
                          required
                        />
                        <select
                          className="field-select"
                          value={newUserRole}
                          onChange={(e) => setNewUserRole(e.target.value as "admin" | "read")}
                        >
                          <option value="read" style={{ color: "#131a2c" }}>Read-only user</option>
                          <option value="admin" style={{ color: "#131a2c" }}>Admin</option>
                        </select>
                      </div>
                      <input
                        className="field-input"
                        placeholder="Optional tag scope (comma-separated)"
                        value={newUserTags}
                        onChange={(e) => setNewUserTags(e.target.value)}
                      />
                      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                        <button className="btn-pill-glass" type="submit" disabled={!newUsername.trim() || newUserPw.length < 8}>
                          <Plus size={13} /> Add user
                        </button>
                        {userNotice && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{userNotice}</span>}
                        {userError && <span className="error-text">{userError}</span>}
                      </div>
                    </form>
                    {usersList.map((u) => (
                      <div key={u.id} className="message-card-head" style={{ padding: "8px 0", borderTop: "1px solid var(--border-soft)", alignItems: "center" }}>
                        <div>
                          <div style={{ fontSize: "0.88rem", fontWeight: 500 }}>
                            {u.display_name || u.username}{" "}
                            <span style={{ color: "var(--ink-muted)" }}>@{u.username}</span>
                            {!u.enabled && <span className="badge" style={{ marginLeft: 6, color: "#ffb8cf" }}>disabled</span>}
                          </div>
                          <div style={{ fontSize: "0.75rem", color: "var(--ink-muted)" }}>
                            {u.role} {u.tag_scope.length > 0 ? `· ${u.tag_scope.join(", ")}` : `· ${strings.allTagsScope}`}
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: 6 }}>
                          <button
                            className="btn-pill-glass"
                            style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                            onClick={async () => {
                              setUserError("");
                              try {
                                await api.patchUser(u.id, { enabled: !u.enabled });
                                refreshKeys().catch(() => {});
                              } catch (err) {
                                setUserError(err instanceof Error ? err.message : "Update failed.");
                              }
                            }}
                          >
                            {u.enabled ? "Disable" : "Enable"}
                          </button>
                          <button
                            className="btn-pill-glass danger"
                            style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                            onClick={async () => {
                              setUserError("");
                              try {
                                await api.deleteUser(u.id);
                                refreshKeys().catch(() => {});
                              } catch (err) {
                                setUserError(err instanceof Error ? err.message : "Delete failed.");
                              }
                            }}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {isAdmin && (
                <section className="topic-section">
                  <div className="topic-header">
                    <KeyRound size={13} />
                    <span>{strings.topicAccessKeys}</span>
                  </div>
                  <div className="setting-card">
                    <h3>{strings.scopedKeysTitle}</h3>
                    <form onSubmit={handleCreateKey} style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 14 }}>
                      <div className="form-grid-2">
                        <input
                          className="field-input"
                          value={keyName}
                          onChange={(e) => setKeyName(e.target.value)}
                          placeholder={strings.keyNamePlaceholder}
                        />
                        <input
                          className="field-input"
                          value={keyTags}
                          onChange={(e) => setKeyTags(e.target.value)}
                          placeholder={strings.keyTagScopePlaceholder}
                        />
                      </div>
                      <div>
                        <button className="btn-pill-glass" type="submit" disabled={!keyName.trim()}>
                          <Plus size={13} />
                          {strings.createReadOnlyKey}
                        </button>
                        <select
                          className="field-select"
                          style={{ width: "auto", marginLeft: 8, padding: "6px 10px", fontSize: "0.78rem" }}
                          value={keyExpiresDays}
                          onChange={(e) => setKeyExpiresDays(e.target.value)}
                          aria-label="Key expiry"
                        >
                          <option value="" style={{ color: "#131a2c" }}>Never expires</option>
                          <option value="7" style={{ color: "#131a2c" }}>Expires in 7d</option>
                          <option value="30" style={{ color: "#131a2c" }}>Expires in 30d</option>
                          <option value="90" style={{ color: "#131a2c" }}>Expires in 90d</option>
                        </select>
                      </div>
                    </form>
                    {createdSecret && (
                      <div className="mono-box" style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <span>{createdSecret}</span>
                        <button
                          className="btn-circle-sm"
                          onClick={() => navigator.clipboard.writeText(createdSecret)}
                          title={strings.copy}
                        >
                          <Copy size={13} />
                        </button>
                      </div>
                    )}
                    {keys.map((k) => (
                      <div key={k.id} className="message-card-head" style={{ padding: "8px 0", borderTop: "1px solid var(--border-soft)" }}>
                        <div>
                          <div style={{ fontSize: "0.88rem", fontWeight: 500 }}>
                            {k.name} <span style={{ color: "var(--ink-muted)" }}>({k.key_prefix}…)</span>
                          </div>
                          <div style={{ fontSize: "0.75rem", color: "var(--ink-muted)" }}>
                            {k.role} {k.tag_scope.length > 0 ? `· ${k.tag_scope.join(", ")}` : `· ${strings.allTagsScope}`}
                          </div>
                        </div>
                        <button
                          className="btn-pill-glass danger"
                          onClick={async () => {
                            await api.revokeApiKey(k.id);
                            refreshKeys();
                          }}
                        >
                          <Trash2 size={12} />
                          {strings.revoke}
                        </button>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {isAdmin && auditEvents.length > 0 && (
                <section className="topic-section">
                  <div className="topic-header">
                    <Shield size={13} />
                    <span>Security Audit Log</span>
                  </div>
                  <div className="setting-card" style={{ maxHeight: 260, overflowY: "auto" }}>
                    {auditEvents.map((ev) => (
                      <div
                        key={ev.id}
                        style={{
                          padding: "6px 0",
                          borderTop: "1px solid var(--border-soft)",
                          fontSize: "0.76rem",
                          display: "flex",
                          justifyContent: "space-between",
                          gap: 10
                        }}
                      >
                        <span style={{ color: "var(--ink-primary)" }}>
                          <strong>{ev.event_type}</strong> {ev.actor ? `· ${ev.actor}` : ""}{" "}
                          <span style={{ color: "var(--ink-muted)" }}>{ev.detail}</span>
                        </span>
                        <span style={{ color: "var(--ink-muted)", whiteSpace: "nowrap" }}>
                          {new Date(ev.created_at).toLocaleTimeString()}
                        </span>
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
