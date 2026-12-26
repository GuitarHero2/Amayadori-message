import { useEffect, useState } from "react";
import { X, Plus, Trash2, Play, Power } from "lucide-react";
import { api, RuleInfo } from "../api/client";
import { UIStrings } from "../i18n";

interface RulesDrawerProps {
  open: boolean;
  strings: UIStrings;
  isAdmin: boolean;
  onClose: () => void;
  onChanged: () => void;
}

function splitList(raw: string): string[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export function RulesDrawer({ open, strings, isAdmin, onClose, onChanged }: RulesDrawerProps) {
  const [rules, setRules] = useState<RuleInfo[]>([]);
  const [name, setName] = useState("");
  const [fromDomains, setFromDomains] = useState("");
  const [subjectContains, setSubjectContains] = useState("");
  const [addTags, setAddTags] = useState("");
  const [emitEvent, setEmitEvent] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  async function refresh() {
    setRules(await api.rules());
  }

  useEffect(() => {
    if (open) {
      setStatusMsg("");
      refresh().catch(() => {});
    }
  }, [open]);

  if (!open) return null;

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !addTags.trim()) return;
    await api.createRule({
      name: name.trim(),
      description: "",
      enabled: true,
      priority: 100,
      conditions: {
        account_emails: [],
        from_contains: [],
        from_domains: splitList(fromDomains),
        to_contains: [],
        subject_contains: splitList(subjectContains),
        body_contains: [],
        subject_regex: null,
        body_regex: null,
        gmail_labels_any: [],
        languages_any: [],
        has_attachments: null
      },
      actions: {
        add_tags: splitList(addTags),
        emit_event: emitEvent.trim() || null
      }
    });
    setName("");
    setFromDomains("");
    setSubjectContains("");
    setAddTags("");
    setEmitEvent("");
    await refresh();
    setStatusMsg(strings.ruleSavedNotice);
  }

  async function handleRerun() {
    const res = await api.rerunRules();
    await refresh();
    setStatusMsg(strings.rulesRerunNotice(res.messages_scanned, res.rule_matches));
    onChanged();
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <header className="drawer-header">
          <div>
            <h2 className="drawer-title">{strings.rulesTitle}</h2>
            <p className="drawer-subtitle" style={{ marginTop: 4 }}>
              {strings.rulesSubtitle}
            </p>
          </div>
          <button className="btn-circle-sm" onClick={onClose} aria-label={strings.close}>
            <X size={16} />
          </button>
        </header>

        <div className="drawer-body">
          {isAdmin && (
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <button className="btn-pill-primary" onClick={handleRerun}>
                <Play size={14} />
                {strings.rerunRules}
              </button>
              {statusMsg && <span style={{ fontSize: "0.82rem", color: "var(--accent-mint)" }}>{statusMsg}</span>}
            </div>
          )}

          {isAdmin && (
            <form className="setting-card" onSubmit={handleCreate} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <h3>{strings.newRule}</h3>
              <div className="form-grid-2">
                <div className="field-group">
                  <label className="field-label">{strings.ruleName}</label>
                  <input className="field-input" value={name} onChange={(e) => setName(e.target.value)} placeholder={strings.ruleNamePlaceholder} />
                </div>
                <div className="field-group">
                  <label className="field-label">{strings.addTagsLabel}</label>
                  <input className="field-input" value={addTags} onChange={(e) => setAddTags(e.target.value)} placeholder={strings.addTagsPlaceholder} />
                </div>
                <div className="field-group">
                  <label className="field-label">{strings.fromDomainsLabel}</label>
                  <input className="field-input" value={fromDomains} onChange={(e) => setFromDomains(e.target.value)} placeholder="amazon.co.jp, stripe.com" />
                </div>
                <div className="field-group">
                  <label className="field-label">{strings.subjectContainsLabel}</label>
                  <input className="field-input" value={subjectContains} onChange={(e) => setSubjectContains(e.target.value)} placeholder="kvitto, factura, 領収書" />
                </div>
                <div className="field-group">
                  <label className="field-label">{strings.emitEventLabel}</label>
                  <input className="field-input" value={emitEvent} onChange={(e) => setEmitEvent(e.target.value)} placeholder="rule.receipt" />
                </div>
              </div>
              <div>
                <button className="btn-pill-glass" type="submit" disabled={!name.trim() || !addTags.trim()}>
                  <Plus size={14} />
                  {strings.createRule}
                </button>
              </div>
            </form>
          )}

          {rules.length === 0 ? (
            <div className="empty-state">{strings.noRulesYet}</div>
          ) : (
            rules.map((r) => (
              <div key={r.id} className="setting-card">
                <div className="message-card-head">
                  <strong style={{ fontSize: "0.95rem" }}>{r.name}</strong>
                  <span className="badge">{strings.matchesLabel(r.match_count)}</span>
                </div>
                <div className="message-meta-row" style={{ marginTop: 8 }}>
                  {r.actions.add_tags.map((t) => (
                    <span key={t} className="badge badge-tag">#{t}</span>
                  ))}
                  {r.conditions.from_domains.map((d) => (
                    <span key={d} className="badge">@{d}</span>
                  ))}
                  {r.conditions.subject_contains.map((s) => (
                    <span key={s} className="badge">subj: {s}</span>
                  ))}
                  {r.actions.emit_event && <span className="badge">event: {r.actions.emit_event}</span>}
                </div>
                {isAdmin && (
                  <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
                    <button
                      className="btn-pill-glass"
                      onClick={async () => {
                        await api.toggleRule(r.id, !r.enabled);
                        refresh();
                      }}
                    >
                      <Power size={13} />
                      {r.enabled ? strings.enabled : strings.paused}
                    </button>
                    <button
                      className="btn-pill-glass danger"
                      onClick={async () => {
                        await api.deleteRule(r.id);
                        refresh();
                        onChanged();
                      }}
                    >
                      <Trash2 size={13} />
                      {strings.delete}
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}
