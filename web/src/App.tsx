import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CloudRain,
  Search,
  X,
  Paperclip,
  SlidersHorizontal,
  Settings,
  RefreshCw,
  MessageSquare,
  Inbox,
  Mail,
  Tag,
  Menu,
  Star,
  AlertCircle,
  ShoppingBag,
  ShieldAlert,
  Archive,
  Trash2
} from "lucide-react";
import {
  AccountInfo,
  api,
  ApiError,
  ArchiveStats,
  AuthIdentity,
  BrandMeta,
  InboxCategory,
  LogosStats,
  MailFolder,
  MessageSummary,
  subscribeEvents,
  TagSummary,
  TranslatorSettings
} from "./api/client";
import { STRINGS, UI_LANGUAGE_OPTIONS, UILang } from "./i18n";
import { getDayPeriod, pickGreeting } from "./greetings";
import { AuthGate } from "./components/AuthGate";
import { RainBackdrop } from "./components/RainBackdrop";
import { SenderAvatar } from "./components/SenderAvatar";
import { ThreadReader } from "./components/ThreadReader";
import { RulesDrawer } from "./components/RulesDrawer";
import { SettingsDrawer } from "./components/SettingsDrawer";

const ACCOUNT_COLORS = ["#7ec4ff", "#c7a6ff", "#f3c68f", "#8ce0c7", "#f29cb8", "#9ea6ff"];

function formatShortDate(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  if (sameDay) {
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}

export default function App() {
  const [identity, setIdentity] = useState<AuthIdentity | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);

  const [uiLang, setUiLang] = useState<UILang>(() => {
    const saved = localStorage.getItem("amayadori_ui_lang") as UILang | null;
    return saved && UI_LANGUAGE_OPTIONS.some((o) => o.code === saved) ? saved : "en";
  });
  const [autoLoadImages, setAutoLoadImages] = useState<boolean>(
    () => localStorage.getItem("amayadori_autoload_images") === "true"
  );
  const [logosMode, setLogosMode] = useState<"off" | "bimi" | "bimi_favicon">(() => {
    const saved = localStorage.getItem("amayadori_logos_mode");
    return saved === "off" || saved === "bimi" || saved === "bimi_favicon" ? saved : "bimi_favicon";
  });
  const [autoTranslateLang, setAutoTranslateLang] = useState<UILang | "off">(() => {
    const saved = localStorage.getItem("amayadori_autotranslate_lang");
    if (saved && UI_LANGUAGE_OPTIONS.some((o) => o.code === saved)) return saved as UILang;
    return "off";
  });
  const [translatorConfig, setTranslatorConfig] = useState<TranslatorSettings | null>(null);
  const strings = STRINGS[uiLang];

  // Time-of-day greeting seed (fresh per page load; period updates automatically every 5 min)
  const [greetingSeed] = useState(() => Math.floor(Math.random() * 10000));
  const [dayPeriod, setDayPeriod] = useState(() => getDayPeriod());
  useEffect(() => {
    const t = window.setInterval(() => setDayPeriod(getDayPeriod()), 5 * 60 * 1000);
    return () => window.clearInterval(t);
  }, []);

  const [stats, setStats] = useState<ArchiveStats | null>(null);
  const [accounts, setAccounts] = useState<AccountInfo[]>([]);
  const [tags, setTags] = useState<TagSummary[]>([]);
  const [brands, setBrands] = useState<Record<string, BrandMeta>>({});
  const [cachedLogoSources, setCachedLogoSources] = useState<Record<string, { source: "bimi" | "favicon"; has_vmc: boolean }>>({});
  const [missingLogoDomains, setMissingLogoDomains] = useState<Set<string>>(() => new Set());
  const [logoStats, setLogoStats] = useState<LogosStats | null>(null);
  const [logoRefreshNonce, setLogoRefreshNonce] = useState(0);
  const [messages, setMessages] = useState<MessageSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loadingList, setLoadingList] = useState(false);

  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [activeFolder, setActiveFolder] = useState<MailFolder>("all_mail");
  const [activeCategory, setActiveCategory] = useState<"all" | InboxCategory>("all");
  const [selectedAccountId, setSelectedAccountId] = useState<string | undefined>(undefined);
  const [selectedTag, setSelectedTag] = useState<string | undefined>(undefined);
  const [onlyAttachments, setOnlyAttachments] = useState(false);
  const [groupThreads, setGroupThreads] = useState(true);

  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [isNarrow, setIsNarrow] = useState(() => window.innerWidth <= 1060);

  const accountColorMap = useMemo(() => {
    const map: Record<string, string> = {};
    accounts.forEach((acc, i) => {
      map[acc.id] = ACCOUNT_COLORS[i % ACCOUNT_COLORS.length];
    });
    return map;
  }, [accounts]);

  const totalSyncedAcrossAccounts = useMemo(
    () => accounts.reduce((acc, a) => acc + (a.synced_count || 0), 0),
    [accounts]
  );

  useEffect(() => {
    const onResize = () => setIsNarrow(window.innerWidth <= 1060);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    document.documentElement.lang = uiLang;
  }, [uiLang]);

  const changeLang = (l: UILang) => {
    setUiLang(l);
    localStorage.setItem("amayadori_ui_lang", l);
  };

  const changeAutoLoadImages = (v: boolean) => {
    setAutoLoadImages(v);
    localStorage.setItem("amayadori_autoload_images", String(v));
  };

  const changeLogosMode = (m: "off" | "bimi" | "bimi_favicon") => {
    setLogosMode(m);
    localStorage.setItem("amayadori_logos_mode", m);
    setLogoRefreshNonce((n) => n + 1);
  };

  const changeAutoTranslateLang = (val: UILang | "off") => {
    setAutoTranslateLang(val);
    localStorage.setItem("amayadori_autotranslate_lang", val);
  };

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(queryInput.trim()), 220);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  useEffect(() => {
    api
      .me()
      .then((me) => setIdentity(me))
      .catch((err) => {
        if (!(err instanceof ApiError && err.status === 401)) {
          console.error(err);
        }
      })
      .finally(() => setCheckingAuth(false));
  }, []);

  const refreshMeta = useCallback(async () => {
    const [st, accs, tgs, catalog, trCfg] = await Promise.all([
      api.stats(),
      api.accounts(),
      api.tags(),
      api.logosCatalog().catch(() => null),
      api.translatorSettings().catch(() => null)
    ]);
    setStats(st);
    setAccounts(accs);
    setTags(tgs);
    if (catalog) {
      setBrands(catalog.brands);
      setCachedLogoSources(catalog.cached);
      setMissingLogoDomains(new Set(catalog.missing || []));
      setLogoStats(catalog.stats);
    }
    if (trCfg) {
      setTranslatorConfig(trCfg);
    }
  }, []);

  const loadMessages = useCallback(
    async (offset = 0, append = false) => {
      setLoadingList(true);
      try {
        const res = await api.messages({
          q: debouncedQuery || undefined,
          folder: activeFolder,
          category: activeFolder === "inbox" && activeCategory !== "all" ? activeCategory : undefined,
          account_id: selectedAccountId,
          tag: selectedTag,
          has_attachments: onlyAttachments ? true : undefined,
          group_by_thread: groupThreads,
          limit: 30,
          offset
        });
        setTotal(res.total);
        setMessages((prev) => (append ? [...prev, ...res.items] : res.items));
        if (!append) setSelectedIds(new Set());
      } finally {
        setLoadingList(false);
      }
    },
    [debouncedQuery, activeFolder, activeCategory, selectedAccountId, selectedTag, onlyAttachments, groupThreads]
  );

  useEffect(() => {
    if (!identity) return;
    refreshMeta().catch(() => {});
  }, [identity, refreshMeta]);

  useEffect(() => {
    if (!identity) return;
    loadMessages(0, false).catch(() => {});
  }, [identity, loadMessages]);

  useEffect(() => {
    if (!identity) return;
    let refreshTimer: number | undefined;
    const unsub = subscribeEvents((type, data) => {
      if (type === "logo.ready" && typeof data.domain === "string") {
        setCachedLogoSources((prev) => ({
          ...prev,
          [data.domain as string]: {
            source: data.source === "favicon" ? "favicon" : "bimi",
            has_vmc: Boolean(data.has_vmc)
          }
        }));
        return;
      }
      if (type === "sync.started") {
        setStats((s) => (s ? { ...s, sync_running: true } : s));
        return;
      }
      if (refreshTimer) window.clearTimeout(refreshTimer);
      refreshTimer = window.setTimeout(() => {
        refreshMeta().catch(() => {});
        loadMessages(0, false).catch(() => {});
      }, 650);
    });
    return () => {
      unsub();
      if (refreshTimer) window.clearTimeout(refreshTimer);
    };
  }, [identity, refreshMeta, loadMessages]);

  if (checkingAuth) {
    return null;
  }

  if (!identity) {
    return <AuthGate strings={strings} onUnlocked={(me) => setIdentity(me)} />;
  }

  const isAdmin = identity.role === "admin";
  const hasAnyError = accounts.some((a) => a.last_sync_status === "error");
  const activeAccount = accounts.find((a) => a.id === selectedAccountId);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleBulkDelete = async () => {
    if (selectedIds.size === 0) return;
    if (!window.confirm(strings.confirmDeleteMany(selectedIds.size))) return;
    const keys = Array.from(selectedIds);
    await api.bulkDelete(groupThreads ? { thread_ids: keys } : { message_ids: keys });
    if (activeThreadId && groupThreads && selectedIds.has(activeThreadId)) {
      setActiveThreadId(null);
    }
    setSelectedIds(new Set());
    refreshMeta().catch(() => {});
    loadMessages(0, false).catch(() => {});
  };

  const handleBulkFlags = async (payload: { in_inbox?: boolean; is_starred?: boolean }) => {
    if (selectedIds.size === 0) return;
    const keys = Array.from(selectedIds);
    await api.bulkFlags(groupThreads ? { thread_ids: keys, ...payload } : { message_ids: keys, ...payload });
    setSelectedIds(new Set());
    refreshMeta().catch(() => {});
    loadMessages(0, false).catch(() => {});
  };

  const folderItems: Array<{ key: MailFolder; label: string; icon: typeof Inbox; count: number }> = [
    { key: "inbox", label: strings.folderInbox, icon: Inbox, count: stats?.folders?.inbox ?? 0 },
    { key: "starred", label: strings.folderStarred, icon: Star, count: stats?.folders?.starred ?? 0 },
    { key: "important", label: strings.folderImportant, icon: AlertCircle, count: stats?.folders?.important ?? 0 },
    { key: "purchases", label: strings.folderPurchases, icon: ShoppingBag, count: stats?.folders?.purchases ?? 0 },
    { key: "all_mail", label: strings.folderAllMail, icon: Mail, count: stats?.folders?.all_mail ?? stats?.total_messages ?? 0 },
    { key: "spam", label: strings.folderSpam, icon: ShieldAlert, count: stats?.folders?.spam ?? 0 }
  ];

  const activeFolderLabel =
    folderItems.find((f) => f.key === activeFolder)?.label || strings.recentHeading;

  const renderSidebarContent = () => (
    <>
      <div className="sidebar-brand">
        <CloudRain size={20} color="#7ec4ff" style={{ flexShrink: 0 }} />
        <div style={{ minWidth: 0 }}>
          <div className="sidebar-brand-title">雨宿りメッセージ</div>
          <div className="sidebar-brand-sub">
            <span className={`sync-dot ${stats?.sync_running ? "syncing" : hasAnyError ? "error" : ""}`} />
            <span>{stats?.sync_running ? strings.syncing : hasAnyError ? strings.syncError : "Amayadori Messages"}</span>
          </div>
        </div>
      </div>

      <div className="nav-section">
        <div className="nav-section-label">{strings.viewsLabel}</div>
        {folderItems.map(({ key, label, icon: Icon, count }) => (
          <button
            key={key}
            className={`nav-item ${activeFolder === key && !onlyAttachments ? "active" : ""}`}
            onClick={() => {
              setActiveFolder(key);
              if (key !== "inbox") setActiveCategory("all");
              setSelectedTag(undefined);
              setOnlyAttachments(false);
              setMobileMenuOpen(false);
            }}
          >
            <span className="nav-item-left">
              <Icon size={15} />
              <span className="nav-item-text">{label}</span>
            </span>
            <span className="nav-count">{count.toLocaleString()}</span>
          </button>
        ))}

        <button
          className={`nav-item ${onlyAttachments ? "active" : ""}`}
          onClick={() => {
            setOnlyAttachments((v) => !v);
            setMobileMenuOpen(false);
          }}
        >
          <span className="nav-item-left">
            <Paperclip size={15} />
            <span className="nav-item-text">{strings.attachments}</span>
          </span>
        </button>

        <button
          className={`nav-item ${groupThreads ? "active" : ""}`}
          onClick={() => setGroupThreads((v) => !v)}
        >
          <span className="nav-item-left">
            <MessageSquare size={15} />
            <span className="nav-item-text">{strings.threads}</span>
          </span>
        </button>
      </div>

      <div className="nav-section">
        <div className="nav-section-label">{strings.tagsLabel}</div>
        {tags.length === 0 ? (
          <div style={{ fontSize: "0.76rem", color: "var(--ink-muted)", padding: "4px 12px" }}>
            {strings.noTagsYet}
          </div>
        ) : (
          tags.map((t) => (
            <button
              key={t.name}
              className={`nav-item ${selectedTag === t.name ? "active" : ""}`}
              onClick={() => {
                setSelectedTag(selectedTag === t.name ? undefined : t.name);
                setMobileMenuOpen(false);
              }}
            >
              <span className="nav-item-left">
                <Tag size={13} />
                <span className="nav-item-text">#{t.name}</span>
              </span>
              <span className="nav-count">{t.count}</span>
            </button>
          ))
        )}
      </div>

      <div className="nav-section">
        <div className="nav-section-label">{strings.accountsLabel}</div>
        <button
          className={`nav-item ${!selectedAccountId ? "active" : ""}`}
          style={{ marginBottom: 4, padding: "6px 12px", fontSize: "0.8rem" }}
          onClick={() => {
            setSelectedAccountId(undefined);
            setMobileMenuOpen(false);
          }}
        >
          <span className="nav-item-left">
            <Mail size={13} />
            <span className="nav-item-text">{strings.allAccounts}</span>
          </span>
          <span className="nav-count">{totalSyncedAcrossAccounts.toLocaleString()}</span>
        </button>
        {accounts.map((acc) => {
          const accColor = accountColorMap[acc.id] || "#7ec4ff";
          const isSyncing = acc.last_sync_status === "syncing" || Boolean(stats?.sync_running);
          const sharePct =
            totalSyncedAcrossAccounts > 0
              ? Math.round((acc.synced_count / totalSyncedAcrossAccounts) * 1000) / 10
              : 0;
          const pct = acc.backfill_done
            ? sharePct
            : acc.total_messages_estimate && acc.total_messages_estimate > 0
              ? Math.min(100, Math.round((acc.synced_count / acc.total_messages_estimate) * 100))
              : 0;
          return (
            <div
              key={acc.id}
              className="sidebar-account"
              style={{
                cursor: "pointer",
                border: selectedAccountId === acc.id ? `1px solid ${accColor}` : "1px solid transparent"
              }}
              title={acc.backfill_done ? strings.shareOfArchive(sharePct) : undefined}
              onClick={() => {
                setSelectedAccountId(selectedAccountId === acc.id ? undefined : acc.id);
                setMobileMenuOpen(false);
              }}
            >
              <div className="sidebar-account-row">
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                  <span className="account-dot" style={{ background: accColor }} />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {acc.email}
                  </span>
                </span>
                <span className={`sync-dot ${isSyncing ? "syncing" : acc.last_sync_status}`} />
              </div>
              <div className="progress-track">
                <div
                  className={`progress-fill ${!acc.backfill_done && isSyncing ? "syncing" : ""}`}
                  style={{ width: `${Math.max(acc.synced_count > 0 ? 3 : 0, pct)}%` }}
                />
              </div>
              <div style={{ fontSize: "0.69rem", color: "var(--ink-muted)", marginTop: 4, display: "flex", justifyContent: "space-between" }}>
                <span>
                  {acc.backfill_done
                    ? acc.synced_count.toLocaleString()
                    : `${acc.synced_count.toLocaleString()}${acc.total_messages_estimate ? ` / ${acc.total_messages_estimate.toLocaleString()}` : ""}`}
                </span>
                {acc.backfill_done && accounts.length > 1 && <span>{sharePct}%</span>}
              </div>
            </div>
          );
        })}
      </div>

      <div className="sidebar-footer">
        {isAdmin && (
          <button className="nav-item" onClick={() => api.triggerSync(true)}>
            <span className="nav-item-left">
              <RefreshCw size={15} />
              <span className="nav-item-text">{stats?.sync_running ? strings.syncing : strings.syncNow}</span>
            </span>
          </button>
        )}
        <button
          className="nav-item"
          onClick={() => {
            setRulesOpen(true);
            setMobileMenuOpen(false);
          }}
        >
          <span className="nav-item-left">
            <SlidersHorizontal size={15} />
            <span className="nav-item-text">{strings.rulesTitle}</span>
          </span>
        </button>
        <button
          className="nav-item"
          onClick={() => {
            setSettingsOpen(true);
            setMobileMenuOpen(false);
          }}
        >
          <span className="nav-item-left">
            <Settings size={15} />
            <span className="nav-item-text">{strings.settingsTitle}</span>
          </span>
        </button>
      </div>
    </>
  );

  return (
    <>
      <RainBackdrop />
      <div className="shell-grid">
        {/* Left Navigation Column (Desktop) */}
        <aside className="sidebar" aria-label="Navigation">
          {renderSidebarContent()}
        </aside>

        {/* Center Message Feed Column */}
        <main className="feed-column">
          <div className="feed-top-blur" aria-hidden="true" />
          <div className="feed-scroll">
            <header className="hero">
              <div className="hero-top-row">
                <button
                  className="btn-circle-sm mobile-only"
                  onClick={() => setMobileMenuOpen(true)}
                  aria-label={strings.openMenu}
                >
                  <Menu size={16} />
                </button>
                <div className="hero-spark">
                  <CloudRain size={15} color="#7ec4ff" />
                  <span>{strings.brand}</span>
                </div>
              </div>

              <h1 className="hero-title">
                {pickGreeting(uiLang, stats?.user_name || "User", dayPeriod, greetingSeed)}
              </h1>
              <p className="hero-subtitle">
                {strings.heroSummary(stats?.total_messages ?? 0, stats?.total_accounts ?? 0)}
              </p>
            </header>

            {/* Clean search card (account switching lives exclusively in the left sidebar) */}
            <section className="glass-lavender" aria-label="Search" style={{ padding: "10px 14px" }}>
              <div className="search-input-wrap">
                <Search size={16} className="search-icon" />
                <input
                  type="text"
                  className="search-input"
                  placeholder={strings.searchPlaceholder}
                  value={queryInput}
                  onChange={(e) => setQueryInput(e.target.value)}
                />
                {queryInput && (
                  <button className="search-clear" onClick={() => setQueryInput("")} aria-label={strings.close}>
                    <X size={15} />
                  </button>
                )}
              </div>
            </section>

            {/* Gmail-style Inbox category tabs */}
            {activeFolder === "inbox" && (
              <div className="category-tabs" role="tablist" aria-label="Inbox categories">
                {(
                  [
                    ["all", strings.catAll, stats?.folders?.inbox ?? 0],
                    ["primary", strings.catPrimary, stats?.inbox_categories?.primary ?? 0],
                    ["promotions", strings.catPromotions, stats?.inbox_categories?.promotions ?? 0],
                    ["social", strings.catSocial, stats?.inbox_categories?.social ?? 0],
                    ["updates", strings.catUpdates, stats?.inbox_categories?.updates ?? 0]
                  ] as const
                ).map(([key, label, count]) => (
                  <button
                    key={key}
                    role="tab"
                    aria-selected={activeCategory === key}
                    className={`category-tab ${activeCategory === key ? "active" : ""}`}
                    onClick={() => setActiveCategory(key)}
                  >
                    <span>{label}</span>
                    <span className="category-tab-count">{count.toLocaleString()}</span>
                  </button>
                ))}
              </div>
            )}

            {/* Bulk selection bar */}
            {isAdmin && selectedIds.size > 0 && (
              <div className="bulk-action-bar">
                <span style={{ fontSize: "0.8rem", fontWeight: 600 }}>
                  {strings.selectedCount(selectedIds.size)}
                </span>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    className="btn-pill-glass"
                    style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                    onClick={() => handleBulkFlags({ is_starred: true })}
                  >
                    <Star size={12} /> {strings.star}
                  </button>
                  <button
                    className="btn-pill-glass"
                    style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                    onClick={() => handleBulkFlags({ in_inbox: false })}
                  >
                    <Archive size={12} /> {strings.archive}
                  </button>
                  <button
                    className="btn-pill-glass danger"
                    style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                    onClick={handleBulkDelete}
                  >
                    <Trash2 size={12} /> {strings.delete}
                  </button>
                  <button
                    className="btn-pill-glass"
                    style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                    onClick={() =>
                      setSelectedIds(new Set(messages.map((m) => (groupThreads ? m.thread_id : m.id))))
                    }
                  >
                    {strings.selectAll}
                  </button>
                  <button
                    className="btn-pill-glass"
                    style={{ padding: "4px 10px", fontSize: "0.74rem" }}
                    onClick={() => setSelectedIds(new Set())}
                  >
                    {strings.clearSelection}
                  </button>
                </div>
              </div>
            )}

            <div className="section-intro">
              <span>
                {activeAccount
                  ? `${activeFolderLabel} · ${activeAccount.email}`
                  : selectedTag
                    ? `#${selectedTag}`
                    : activeFolderLabel}
              </span>
              <span style={{ fontSize: "0.78rem", color: "var(--ink-muted)" }}>
                {total.toLocaleString()}
              </span>
            </div>

            <section className="message-stack" aria-label="Messages">
              {messages.map((msg, idx) => {
                const accColor = accountColorMap[msg.account_id] || "#7ec4ff";
                const selKey = groupThreads ? msg.thread_id : msg.id;
                const isChecked = selectedIds.has(selKey);
                return (
                  <article
                    key={msg.id}
                    className={`glass-card message-card ${activeThreadId === msg.thread_id ? "selected" : ""}`}
                    style={{ animationDelay: `${Math.min(480 + idx * 38, 920)}ms` }}
                    onClick={() => setActiveThreadId(msg.thread_id)}
                  >
                    <div className="message-card-row">
                      {isAdmin && (
                        <input
                          type="checkbox"
                          className="select-check"
                          checked={isChecked}
                          aria-label={`Select ${msg.subject}`}
                          onClick={(e) => e.stopPropagation()}
                          onChange={() => toggleSelect(selKey)}
                        />
                      )}
                      <SenderAvatar
                        key={`${msg.id}-${logoRefreshNonce}`}
                        fromEmail={msg.from_email}
                        fromName={msg.from_name}
                        brands={brands}
                        cachedSources={cachedLogoSources}
                        missingDomains={missingLogoDomains}
                        logosEnabled={logosMode !== "off"}
                        faviconFallback={logosMode === "bimi_favicon"}
                        size={38}
                      />
                      <div className="message-card-main">
                        <div className="message-card-head">
                          <span className="sender-name">{msg.from_name || msg.from_email || msg.sender_display}</span>
                          <span className="message-date" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                            {msg.is_starred && <Star size={11} fill="#f3c68f" color="#f3c68f" />}
                            {formatShortDate(msg.date_utc)}
                          </span>
                        </div>
                        <h2 className="message-subject">{msg.subject}</h2>
                        <p className="message-snippet">{msg.snippet}</p>
                        <div className="message-meta-row">
                          <span className="badge" title={msg.account_email}>
                            <span className="account-dot" style={{ background: accColor }} />
                            {msg.account_email.split("@")[0]}
                          </span>
                          {msg.is_purchase && <span className="badge badge-tag">{strings.folderPurchases}</span>}
                          {msg.is_spam && <span className="badge" style={{ color: "#ffb8cf" }}>{strings.folderSpam}</span>}
                          {msg.tags.map((t) => (
                            <span key={t} className="badge badge-tag">
                              #{t}
                            </span>
                          ))}
                          {msg.has_attachments && (
                            <span className="badge">
                              <Paperclip size={11} />
                            </span>
                          )}
                          {msg.message_count > 1 && <span className="badge">{msg.message_count}</span>}
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}

              {!loadingList && messages.length === 0 && (
                <div className="glass-card empty-state">{strings.emptyArchive}</div>
              )}
            </section>

            {messages.length < total && (
              <div className="load-more-wrap">
                <button
                  className="btn-pill-primary"
                  disabled={loadingList}
                  onClick={() => loadMessages(messages.length, true)}
                >
                  {strings.loadMore}
                </button>
              </div>
            )}
          </div>
        </main>

        {/* Right Full-Height Reading Pane (Desktop) */}
        <section className="reader-pane" aria-label="Message reader">
          <ThreadReader
            threadId={activeThreadId}
            strings={strings}
            uiLang={uiLang}
            isAdmin={isAdmin}
            autoLoadImages={autoLoadImages}
            autoTranslateLang={autoTranslateLang}
            translatorEnabled={Boolean(translatorConfig && translatorConfig.provider !== "off")}
            totalMessages={stats?.total_messages ?? 0}
            totalAccounts={stats?.total_accounts ?? 0}
            accountColorMap={accountColorMap}
            brands={brands}
            cachedLogoSources={cachedLogoSources}
            missingLogoDomains={missingLogoDomains}
            logosEnabled={logosMode !== "off"}
            faviconFallback={logosMode === "bimi_favicon"}
            onClose={() => setActiveThreadId(null)}
            onTagsChanged={() => {
              refreshMeta().catch(() => {});
              loadMessages(0, false).catch(() => {});
            }}
            onDeleted={() => {
              refreshMeta().catch(() => {});
              loadMessages(0, false).catch(() => {});
            }}
          />
        </section>

        {/* Mobile slide-in sidebar drawer */}
        {isNarrow && mobileMenuOpen && (
          <div className="drawer-backdrop left" onClick={() => setMobileMenuOpen(false)}>
            <aside className="mobile-sidebar-panel" onClick={(e) => e.stopPropagation()}>
              {renderSidebarContent()}
            </aside>
          </div>
        )}

        {/* Mobile full-screen reader drawer */}
        {isNarrow && activeThreadId && (
          <div className="drawer-backdrop" onClick={() => setActiveThreadId(null)}>
            <aside className="drawer-panel reader-drawer-mobile" onClick={(e) => e.stopPropagation()}>
              <ThreadReader
                threadId={activeThreadId}
                strings={strings}
                uiLang={uiLang}
                isAdmin={isAdmin}
                autoLoadImages={autoLoadImages}
                autoTranslateLang={autoTranslateLang}
                translatorEnabled={Boolean(translatorConfig && translatorConfig.provider !== "off")}
                totalMessages={stats?.total_messages ?? 0}
                totalAccounts={stats?.total_accounts ?? 0}
                accountColorMap={accountColorMap}
                brands={brands}
                cachedLogoSources={cachedLogoSources}
                missingLogoDomains={missingLogoDomains}
                logosEnabled={logosMode !== "off"}
                faviconFallback={logosMode === "bimi_favicon"}
                onClose={() => setActiveThreadId(null)}
                onTagsChanged={() => {
                  refreshMeta().catch(() => {});
                  loadMessages(0, false).catch(() => {});
                }}
                onDeleted={() => {
                  refreshMeta().catch(() => {});
                  loadMessages(0, false).catch(() => {});
                }}
              />
            </aside>
          </div>
        )}

        <RulesDrawer
          open={rulesOpen}
          strings={strings}
          isAdmin={isAdmin}
          onClose={() => setRulesOpen(false)}
          onChanged={() => {
            refreshMeta().catch(() => {});
            loadMessages(0, false).catch(() => {});
          }}
        />

        <SettingsDrawer
          open={settingsOpen}
          strings={strings}
          uiLang={uiLang}
          onChangeLang={changeLang}
          autoLoadImages={autoLoadImages}
          onChangeAutoLoadImages={changeAutoLoadImages}
          autoTranslateLang={autoTranslateLang}
          onChangeAutoTranslateLang={changeAutoTranslateLang}
          translatorConfig={translatorConfig}
          onTranslatorSaved={(cfg) => setTranslatorConfig(cfg)}
          logosMode={logosMode}
          onChangeLogosMode={changeLogosMode}
          logoStats={logoStats}
          onLogosCleared={() => {
            setCachedLogoSources({});
            setLogoRefreshNonce((n) => n + 1);
            refreshMeta().catch(() => {});
          }}
          stats={stats}
          accounts={accounts}
          accountColorMap={accountColorMap}
          identity={identity}
          isAdmin={isAdmin}
          onClose={() => setSettingsOpen(false)}
          onSync={() => api.triggerSync(true)}
          onReindexed={() => {
            refreshMeta().catch(() => {});
            loadMessages(0, false).catch(() => {});
          }}
          onLogout={async () => {
            await api.logout();
            setIdentity(null);
            setSettingsOpen(false);
          }}
        />
      </div>
    </>
  );
}
