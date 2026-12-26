import { useEffect, useRef, useState } from "react";
import {
  X,
  Download,
  Paperclip,
  Shield,
  Tag,
  Image as ImageIcon,
  CloudRain,
  FileText,
  Languages,
  Star,
  Archive,
  Inbox,
  AlertCircle,
  ShieldAlert,
  Trash2
} from "lucide-react";
import { api, BrandMeta, ThreadResponse, TranslationResponse } from "../api/client";
import { UI_LANGUAGE_OPTIONS, UILang, UIStrings } from "../i18n";
import { SenderAvatar } from "./SenderAvatar";

interface ThreadReaderProps {
  threadId: string | null;
  strings: UIStrings;
  uiLang: UILang;
  isAdmin: boolean;
  autoLoadImages: boolean;
  autoTranslateLang: UILang | "off";
  translatorEnabled: boolean;
  totalMessages: number;
  totalAccounts: number;
  accountColorMap: Record<string, string>;
  brands: Record<string, BrandMeta>;
  cachedLogoSources: Record<string, { source: "bimi" | "favicon"; has_vmc: boolean }>;
  missingLogoDomains?: Set<string>;
  logosEnabled: boolean;
  faviconFallback: boolean;
  onClose: () => void;
  onTagsChanged: () => void;
  onDeleted?: () => void;
}

const DANGEROUS_EXT_RE = /\.(html?|svg|xhtml|xml|js|jse|vbs|vbe|wsf|hta|lnk|ps1|bat|cmd|exe|msi|scr|com|pif|iso|img|jar|docm|xlsm|pptm)$/i;

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function ThreadReader({
  threadId,
  strings,
  uiLang,
  isAdmin,
  autoLoadImages,
  autoTranslateLang,
  translatorEnabled,
  totalMessages,
  totalAccounts,
  accountColorMap,
  brands,
  cachedLogoSources,
  missingLogoDomains,
  logosEnabled,
  faviconFallback,
  onClose,
  onTagsChanged,
  onDeleted
}: ThreadReaderProps) {
  const [thread, setThread] = useState<ThreadResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [viewModeByMsg, setViewModeByMsg] = useState<Record<string, "html" | "text">>({});
  const [imagesAllowedByMsg, setImagesAllowedByMsg] = useState<Record<string, boolean>>({});
  const [frameHeights, setFrameHeights] = useState<Record<string, number>>({});
  const [newTagByMsg, setNewTagByMsg] = useState<Record<string, string>>({});
  const [sourceLang, setSourceLang] = useState<string>("auto");
  const [targetLang, setTargetLang] = useState<UILang>(autoTranslateLang === "off" ? uiLang : autoTranslateLang);
  const [translations, setTranslations] = useState<Record<string, TranslationResponse & { source_lang: string }>>({});
  const [translatingByMsg, setTranslatingByMsg] = useState<Record<string, boolean>>({});
  const [translateErrByMsg, setTranslateErrByMsg] = useState<Record<string, string>>({});
  const iframeRefs = useRef<Record<string, HTMLIFrameElement | null>>({});

  useEffect(() => {
    setTargetLang(autoTranslateLang === "off" ? uiLang : autoTranslateLang);
  }, [autoTranslateLang, uiLang]);

  // Listen for auto-resize postMessages from our sandboxed nonce script (no allow-same-origin needed).
  useEffect(() => {
    const onMessage = (ev: MessageEvent) => {
      const data = ev.data;
      if (!data || data.type !== "amayadori-frame-height" || typeof data.id !== "string") return;
      const frame = iframeRefs.current[data.id];
      if (frame && ev.source && ev.source !== frame.contentWindow) return;
      const h = Number(data.height);
      if (!Number.isFinite(h) || h <= 0) return;
      const clamped = Math.min(40000, Math.max(120, Math.ceil(h) + 4));
      setFrameHeights((prev) => (prev[data.id] === clamped ? prev : { ...prev, [data.id]: clamped }));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  // Close on Escape key
  useEffect(() => {
    if (!threadId) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        const tag = (ev.target as HTMLElement | null)?.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [threadId, onClose]);

  async function runTranslate(messageId: string, lang: UILang, fromLang = sourceLang) {
    setTranslatingByMsg((p) => ({ ...p, [messageId]: true }));
    setTranslateErrByMsg((p) => ({ ...p, [messageId]: "" }));
    try {
      const res = await api.translateMessage(messageId, lang, fromLang);
      setTranslations((p) => ({ ...p, [messageId]: { ...res, source_lang: fromLang } }));
    } catch (err) {
      setTranslateErrByMsg((p) => ({
        ...p,
        [messageId]: err instanceof Error ? err.message : "Translation failed"
      }));
    } finally {
      setTranslatingByMsg((p) => ({ ...p, [messageId]: false }));
    }
  }

  useEffect(() => {
    if (!threadId) {
      setThread(null);
      return;
    }
    let alive = true;
    setLoading(true);
    setTranslations({});
    setTranslateErrByMsg({});
    setFrameHeights({});
    api
      .thread(threadId)
      .then((data) => {
        if (!alive) return;
        setThread(data);
        const initialModes: Record<string, "html" | "text"> = {};
        const initialImgs: Record<string, boolean> = {};
        for (const m of data.messages) {
          initialModes[m.id] = m.has_html ? "html" : "text";
          initialImgs[m.id] = autoLoadImages;
        }
        setViewModeByMsg(initialModes);
        setImagesAllowedByMsg(initialImgs);
        if (autoTranslateLang !== "off" && translatorEnabled) {
          for (const m of data.messages) {
            runTranslate(m.id, autoTranslateLang);
          }
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [threadId, autoLoadImages, autoTranslateLang, translatorEnabled]);

  if (!threadId) {
    return (
      <div className="reader-pane-empty">
        <CloudRain size={28} color="#7ec4ff" style={{ opacity: 0.8 }} />
        <div style={{ fontSize: "1.06rem", fontWeight: 600, color: "var(--ink-primary)" }}>
          {strings.selectPromptTitle}
        </div>
        <div style={{ fontSize: "0.86rem", color: "var(--ink-muted)", maxWidth: "36ch" }}>
          {strings.selectPromptBody(totalMessages, totalAccounts)}
        </div>
      </div>
    );
  }

  async function handleAddTag(messageId: string, e: React.FormEvent) {
    e.preventDefault();
    const val = (newTagByMsg[messageId] || "").trim();
    if (!val) return;
    const res = await api.addTags(messageId, [val]);
    setNewTagByMsg((p) => ({ ...p, [messageId]: "" }));
    setThread((prev) =>
      prev
        ? {
            ...prev,
            messages: prev.messages.map((m) => (m.id === messageId ? { ...m, tags: res.tags } : m))
          }
        : prev
    );
    onTagsChanged();
  }

  async function handleRemoveTag(messageId: string, tag: string) {
    const res = await api.removeTag(messageId, tag);
    setThread((prev) =>
      prev
        ? {
            ...prev,
            messages: prev.messages.map((m) => (m.id === messageId ? { ...m, tags: res.tags } : m))
          }
        : prev
    );
    onTagsChanged();
  }

  async function handleFlag(
    messageId: string,
    payload: {
      in_inbox?: boolean;
      is_starred?: boolean;
      important_override?: number | null;
      spam_override?: number | null;
    }
  ) {
    const updated = await api.patchMessageFlags(messageId, payload);
    setThread((prev) =>
      prev
        ? {
            ...prev,
            messages: prev.messages.map((m) =>
              m.id === messageId
                ? {
                    ...m,
                    in_inbox: Boolean(updated.in_inbox),
                    is_starred: Boolean(updated.is_starred),
                    is_important: Boolean(updated.is_important),
                    important_override: (updated.important_override as number | null) ?? null,
                    is_spam: Boolean(updated.is_spam),
                    spam_override: (updated.spam_override as number | null) ?? null
                  }
                : m
            )
          }
        : prev
    );
    onTagsChanged();
  }

  async function handleDeleteMessage(messageId: string) {
    if (!window.confirm(strings.confirmDeleteOne)) return;
    await api.deleteMessage(messageId);
    const remaining = (thread?.messages || []).filter((m) => m.id !== messageId);
    if (remaining.length === 0) {
      onDeleted?.();
      onClose();
    } else {
      setThread((prev) =>
        prev ? { ...prev, messages: remaining, message_count: remaining.length } : prev
      );
      onTagsChanged();
    }
  }

  const latestMsg = thread?.messages[thread.messages.length - 1];

  return (
    <div key={threadId} className="reader-inner">
      {/* Compact sticky top bar with Close + quick message actions */}
      <header className="reader-header">
        <div style={{ minWidth: 0, flex: 1 }}>
          <h2 className="reader-title">{thread?.subject || strings.loading}</h2>
          {thread && (
            <div style={{ fontSize: "0.78rem", color: "var(--ink-muted)", marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {strings.messageCount(thread.message_count)} · {thread.participants.join(", ")}
            </div>
          )}
        </div>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
          {isAdmin && latestMsg && (
            <>
              <button
                className={`btn-circle-sm ${latestMsg.is_starred ? "active-star" : ""}`}
                title={latestMsg.is_starred ? strings.unstar : strings.star}
                onClick={() => handleFlag(latestMsg.id, { is_starred: !latestMsg.is_starred })}
              >
                <Star size={15} fill={latestMsg.is_starred ? "#f3c68f" : "none"} color={latestMsg.is_starred ? "#f3c68f" : "currentColor"} />
              </button>
              <button
                className="btn-circle-sm"
                title={latestMsg.in_inbox ? strings.archive : strings.moveToInbox}
                onClick={() => handleFlag(latestMsg.id, { in_inbox: !latestMsg.in_inbox })}
              >
                {latestMsg.in_inbox ? <Archive size={15} /> : <Inbox size={15} />}
              </button>
              <button
                className={`btn-circle-sm ${latestMsg.is_important ? "active-imp" : ""}`}
                title={latestMsg.is_important ? strings.markNotImportant : strings.markImportant}
                onClick={() => handleFlag(latestMsg.id, { important_override: latestMsg.is_important ? 0 : 1 })}
              >
                <AlertCircle size={15} color={latestMsg.is_important ? "#7ec4ff" : "currentColor"} />
              </button>
              <button
                className="btn-circle-sm"
                title={latestMsg.is_spam ? strings.notSpam : strings.markSpam}
                onClick={() => handleFlag(latestMsg.id, { spam_override: latestMsg.is_spam ? 0 : 1 })}
              >
                <ShieldAlert size={15} color={latestMsg.is_spam ? "#f29cb8" : "currentColor"} />
              </button>
              <button
                className="btn-circle-sm"
                title={strings.delete}
                onClick={() => handleDeleteMessage(latestMsg.id)}
              >
                <Trash2 size={15} color="#ffb8cf" />
              </button>
            </>
          )}
          <button className="btn-circle-sm" onClick={onClose} aria-label={strings.close} title={`${strings.close} (Esc)`}>
            <X size={16} />
          </button>
        </div>
      </header>

      {/* Single natural full-pane scroll container — no card-inside-card boxes */}
      <div className="reader-scroll">
        {loading && <div className="empty-state">{strings.loadingThread}</div>}

        {!loading &&
          thread?.messages.map((msg, idx) => {
            const mode = viewModeByMsg[msg.id] ?? (msg.has_html ? "html" : "text");
            const imgsAllowed = imagesAllowedByMsg[msg.id] ?? autoLoadImages;
            const accColor = accountColorMap[msg.account_id] || "#8ab4ff";
            const dynHeight = frameHeights[msg.id];

            return (
              <article
                key={msg.id}
                className={`reader-message-flat ${idx > 0 ? "with-divider" : ""}`}
              >
                <div className="reader-message-top">
                  <div className="message-card-row" style={{ alignItems: "center" }}>
                    <SenderAvatar
                      fromEmail={msg.from_email}
                      fromName={msg.from_name}
                      brands={brands}
                      cachedSources={cachedLogoSources}
                      missingDomains={missingLogoDomains}
                      logosEnabled={logosEnabled}
                      faviconFallback={faviconFallback}
                      size={38}
                    />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="message-card-head" style={{ marginBottom: 2 }}>
                        <span className="sender-name" style={{ color: "var(--ink-primary)", fontSize: "0.92rem" }}>
                          {msg.sender_display}
                        </span>
                        <span className="message-date">{new Date(msg.date_utc).toLocaleString()}</span>
                      </div>
                      <div
                        style={{
                          fontSize: "0.77rem",
                          color: "var(--ink-muted)",
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          flexWrap: "wrap"
                        }}
                      >
                        <span>
                          {strings.toLabel}: {msg.to.map((a) => a.email || a.name).join(", ") || "—"}
                        </span>
                        <span className="badge" style={{ padding: "2px 8px" }}>
                          <span className="account-dot" style={{ background: accColor }} />
                          {msg.account_email}
                        </span>
                        {msg.is_purchase && <span className="badge badge-tag">{strings.folderPurchases}</span>}
                        {msg.is_important && <span className="badge">{strings.folderImportant}</span>}
                        {msg.is_spam && <span className="badge" style={{ color: "#ffb8cf" }}>{strings.folderSpam}</span>}
                      </div>
                    </div>
                  </div>

                  <div className="reader-toolbar">
                    {msg.has_html && (
                      <>
                        <button
                          className={`btn-pill-glass ${mode === "html" ? "active" : ""}`}
                          onClick={() => setViewModeByMsg((p) => ({ ...p, [msg.id]: "html" }))}
                        >
                          <Shield size={12} />
                          {strings.richHtml}
                        </button>
                        <button
                          className={`btn-pill-glass ${mode === "text" ? "active" : ""}`}
                          onClick={() => setViewModeByMsg((p) => ({ ...p, [msg.id]: "text" }))}
                        >
                          <FileText size={12} />
                          {strings.cleanText}
                        </button>
                      </>
                    )}
                    {msg.has_html && mode === "html" && msg.has_remote_images && (
                      <button
                        className={`btn-pill-glass ${imgsAllowed ? "active" : ""}`}
                        onClick={() => setImagesAllowedByMsg((p) => ({ ...p, [msg.id]: !imgsAllowed }))}
                      >
                        <ImageIcon size={12} />
                        {imgsAllowed ? strings.imagesLoaded : strings.loadRemoteImages}
                      </button>
                    )}
                    <a className="btn-pill-glass" href={msg.raw_download_url} download>
                      <Download size={12} />
                      {strings.rawEml}
                    </a>
                    <div
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 5,
                        padding: "3px 5px 3px 8px",
                        borderRadius: 9999,
                        border: "1px solid var(--border-pill)",
                        background: "rgba(16, 22, 38, 0.42)"
                      }}
                    >
                      <select
                        aria-label="Source language"
                        style={{
                          border: "none",
                          background: "transparent",
                          color: "var(--ink-primary)",
                          fontFamily: "inherit",
                          fontSize: "0.78rem",
                          outline: "none",
                          cursor: "pointer"
                        }}
                        value={sourceLang}
                        onChange={(e) => setSourceLang(e.target.value)}
                      >
                        <option value="auto" style={{ color: "#131a2c" }}>Auto</option>
                        {UI_LANGUAGE_OPTIONS.map((o) => (
                          <option key={o.code} value={o.code} style={{ color: "#131a2c" }}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                      <span style={{ color: "var(--ink-muted)", fontSize: "0.78rem" }}>→</span>
                      <select
                        aria-label="Target language"
                        style={{
                          border: "none",
                          background: "transparent",
                          color: "var(--ink-primary)",
                          fontFamily: "inherit",
                          fontSize: "0.78rem",
                          outline: "none",
                          cursor: "pointer"
                        }}
                        value={targetLang}
                        onChange={(e) => setTargetLang(e.target.value as UILang)}
                      >
                        {UI_LANGUAGE_OPTIONS.map((o) => (
                          <option key={o.code} value={o.code} style={{ color: "#131a2c" }}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                      <button
                        className={`btn-pill-glass ${translations[msg.id] ? "active" : ""}`}
                        style={{ padding: "5px 12px" }}
                        disabled={translatingByMsg[msg.id]}
                        onClick={() => {
                          const active = translations[msg.id];
                          if (active && active.target_lang === targetLang && active.source_lang === sourceLang) {
                            setTranslations((p) => {
                              const copy = { ...p };
                              delete copy[msg.id];
                              return copy;
                            });
                          } else {
                            runTranslate(msg.id, targetLang, sourceLang);
                          }
                        }}
                      >
                        <Languages size={12} />
                        {translatingByMsg[msg.id]
                          ? strings.translating
                          : translations[msg.id] &&
                              translations[msg.id].target_lang === targetLang &&
                              translations[msg.id].source_lang === sourceLang
                            ? strings.showOriginal
                            : strings.translate}
                      </button>
                    </div>
                  </div>

                  {translateErrByMsg[msg.id] && (
                    <p className="error-text" style={{ margin: "10px 0 0" }}>
                      {translateErrByMsg[msg.id]}
                    </p>
                  )}

                  {translations[msg.id] && (
                    <div className="translation-box" style={{ padding: "9px 14px", marginTop: 10 }}>
                      <div className="translation-head" style={{ marginBottom: translations[msg.id].translated_subject ? 4 : 0 }}>
                        <span>
                          {strings.translatedTo(
                            UI_LANGUAGE_OPTIONS.find((o) => o.code === translations[msg.id].target_lang)?.label ||
                              translations[msg.id].target_lang
                          )}
                        </span>
                        <span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
                          <span className="badge">
                            {translations[msg.id].provider}
                            {translations[msg.id].cached ? " · cached" : ""}
                          </span>
                          <button
                            className="btn-pill-glass"
                            style={{ padding: "2px 10px", fontSize: "0.72rem" }}
                            onClick={() =>
                              setTranslations((p) => {
                                const copy = { ...p };
                                delete copy[msg.id];
                                return copy;
                              })
                            }
                          >
                            {strings.showOriginal}
                          </button>
                        </span>
                      </div>
                      {translations[msg.id].translated_subject && (
                        <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--ink-primary)" }}>
                          {translations[msg.id].translated_subject}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {mode === "html" && msg.html_preview_url ? (
                  <iframe
                    ref={(el) => {
                      iframeRefs.current[msg.id] = el;
                    }}
                    key={`${msg.id}-${imgsAllowed}-${translations[msg.id]?.target_lang ?? "orig"}-${translations[msg.id]?.source_lang ?? "auto"}`}
                    title={`Email HTML ${msg.id}`}
                    className="reader-html-frame-full"
                    style={{ height: dynHeight ? `${dynHeight}px` : "480px", minHeight: 160 }}
                    sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
                    scrolling="auto"
                    src={
                      `${msg.html_preview_url}?allow_remote_images=${imgsAllowed}` +
                      (translations[msg.id]
                        ? `&translate_to=${encodeURIComponent(translations[msg.id].target_lang)}&translate_from=${encodeURIComponent(translations[msg.id].source_lang)}`
                        : "")
                    }
                  />
                ) : (
                  <div className="reader-body-text reader-body-padded">
                    {translations[msg.id]?.translated_body || msg.body || msg.snippet}
                  </div>
                )}

                <div className="reader-message-footer">
                  {msg.attachments.filter((a) => !a.is_inline).length > 0 && (
                    <div style={{ marginBottom: 14 }}>
                      <div className="field-label" style={{ marginBottom: 8 }}>
                        <Paperclip size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />
                        {strings.attachments}
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                        {msg.attachments
                          .filter((a) => !a.is_inline)
                          .map((att) => {
                            const risky = DANGEROUS_EXT_RE.test(att.filename.trim());
                            return (
                              <a
                                key={att.id}
                                className="btn-pill-glass"
                                style={risky ? { borderColor: "rgba(243, 198, 143, 0.55)", color: "#ffd8a6" } : undefined}
                                title={risky ? "Warning: active or executable file type" : undefined}
                                href={att.download_url}
                                download
                                onClick={(e) => {
                                  if (
                                    risky &&
                                    !window.confirm(
                                      `Warning: "${att.filename}" is an active/executable file type. Download only if you trust the sender.`
                                    )
                                  ) {
                                    e.preventDefault();
                                  }
                                }}
                              >
                                {risky ? <ShieldAlert size={12} color="#f3c68f" /> : <Download size={12} />}
                                {att.filename} · {formatBytes(att.byte_size)}
                              </a>
                            );
                          })}
                      </div>
                    </div>
                  )}

                  <div className="message-meta-row" style={{ marginTop: 0 }}>
                    <Tag size={12} color="var(--ink-muted)" />
                    {msg.tags.map((t) => (
                      <span
                        key={t}
                        className="badge badge-tag"
                        style={{ cursor: isAdmin ? "pointer" : "default" }}
                        title={isAdmin ? strings.clickToRemove : undefined}
                        onClick={() => isAdmin && handleRemoveTag(msg.id, t)}
                      >
                        #{t} {isAdmin ? "×" : ""}
                      </span>
                    ))}
                    {msg.gmail_labels.map((lbl) => (
                      <span key={lbl} className="badge">
                        {lbl}
                      </span>
                    ))}
                  </div>

                  {isAdmin && (
                    <form onSubmit={(e) => handleAddTag(msg.id, e)} style={{ marginTop: 10 }}>
                      <input
                        className="field-input"
                        style={{ padding: "7px 12px", fontSize: "0.81rem", borderRadius: 9999, maxWidth: 280 }}
                        placeholder={strings.addTagPlaceholder}
                        value={newTagByMsg[msg.id] || ""}
                        onChange={(e) => setNewTagByMsg((p) => ({ ...p, [msg.id]: e.target.value }))}
                      />
                    </form>
                  )}
                </div>
              </article>
            );
          })}
      </div>
    </div>
  );
}
