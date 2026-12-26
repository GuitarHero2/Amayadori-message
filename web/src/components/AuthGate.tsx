import { useEffect, useState } from "react";
import { CloudRain, Lock, UserPlus, KeyRound } from "lucide-react";
import { api, AuthIdentity, AuthStatusResponse } from "../api/client";
import { UIStrings } from "../i18n";
import { RainBackdrop } from "./RainBackdrop";

interface AuthGateProps {
  strings: UIStrings;
  onUnlocked: (identity: AuthIdentity) => void;
}

export function AuthGate({ strings, onUnlocked }: AuthGateProps) {
  const [authStatus, setAuthStatus] = useState<AuthStatusResponse | null>(null);
  const [mode, setMode] = useState<"login" | "register" | "apikey">("login");

  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [totpCode, setTotpCode] = useState("");
  const [needTotp, setNeedTotp] = useState(false);
  const [setupAdminKey, setSetupAdminKey] = useState("");
  const [apiKey, setApiKey] = useState("");

  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .authStatus()
      .then((st) => {
        setAuthStatus(st);
        if (!st.has_users) {
          setMode("register");
        }
      })
      .catch(() => {
        setMode("apikey");
      });
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "apikey") {
        if (!apiKey.trim()) return;
        onUnlocked(await api.login(apiKey.trim()));
      } else if (mode === "register") {
        if (password !== confirmPw) {
          setError("Passwords do not match.");
          return;
        }
        onUnlocked(
          await api.register({
            username: username.trim(),
            password,
            display_name: displayName.trim() || undefined,
            admin_key: setupAdminKey.trim() || undefined
          })
        );
      } else {
        onUnlocked(await api.loginPassword(username.trim(), password, needTotp ? totpCode.trim() : undefined));
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Authentication failed";
      if (msg === "totp_required") {
        setNeedTotp(true);
        setError("Enter your 6-digit 2FA or recovery code.");
      } else {
        setError(msg);
      }
    } finally {
      setBusy(false);
    }
  }

  const isBootstrap = authStatus !== null && !authStatus.has_users;
  const canRegister = authStatus?.registration_open ?? false;

  return (
    <>
      <RainBackdrop />
      <div className="auth-screen">
        <form className="glass-lavender auth-card" onSubmit={submit}>
          <div className="hero-spark" style={{ marginBottom: 14 }}>
            <CloudRain size={18} color="#7ec4ff" />
            <span>AMAYADORI · 雨宿り</span>
          </div>
          <h1 className="hero-title" style={{ fontSize: "2rem" }}>
            {strings.unlockTitle}
          </h1>
          <p className="drawer-subtitle" style={{ fontSize: "0.9rem", marginBottom: 16 }}>
            {isBootstrap && mode === "register"
              ? "Create your admin account to get started."
              : mode === "register"
                ? "Create a read-only account."
                : strings.unlockSubtitle}
          </p>

          <div style={{ display: "flex", gap: 6, marginBottom: 16, flexWrap: "wrap" }}>
            {authStatus?.has_users && (
              <button
                type="button"
                className={`pill-chip ${mode === "login" ? "active" : ""}`}
                onClick={() => {
                  setMode("login");
                  setError("");
                }}
              >
                <Lock size={12} /> Sign in
              </button>
            )}
            {canRegister && (
              <button
                type="button"
                className={`pill-chip ${mode === "register" ? "active" : ""}`}
                onClick={() => {
                  setMode("register");
                  setError("");
                }}
              >
                <UserPlus size={12} /> {isBootstrap ? "Create admin" : "Register"}
              </button>
            )}
            <button
              type="button"
              className={`pill-chip ${mode === "apikey" ? "active" : ""}`}
              onClick={() => {
                setMode("apikey");
                setError("");
              }}
            >
              <KeyRound size={12} /> API key
            </button>
          </div>

          {(mode === "login" || mode === "register") && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 14 }}>
              <input
                type="text"
                className="field-input"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Username"
                autoComplete="username"
                autoFocus
                required
              />
              {mode === "register" && (
                <input
                  type="text"
                  className="field-input"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Display name (optional)"
                />
              )}
              <input
                type="password"
                className="field-input"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "register" ? "Password (min 8 characters)" : "Password"}
                autoComplete={mode === "register" ? "new-password" : "current-password"}
                required
              />
              {mode === "register" && (
                <input
                  type="password"
                  className="field-input"
                  value={confirmPw}
                  onChange={(e) => setConfirmPw(e.target.value)}
                  placeholder="Confirm password"
                  autoComplete="new-password"
                  required
                />
              )}
              {mode === "login" && needTotp && (
                <input
                  type="text"
                  className="field-input"
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value)}
                  placeholder="6-digit 2FA or recovery code"
                  autoComplete="one-time-code"
                  autoFocus
                  required
                />
              )}
              {isBootstrap && mode === "register" && !authStatus.bootstrap_allowed && (
                <input
                  type="password"
                  className="field-input"
                  value={setupAdminKey}
                  onChange={(e) => setSetupAdminKey(e.target.value)}
                  placeholder="AMAYADORI_MSG_ADMIN_KEY (required for remote setup)"
                  required
                />
              )}
            </div>
          )}

          {mode === "apikey" && (
            <div className="field-group" style={{ marginBottom: 14 }}>
              <input
                type="password"
                className="field-input"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={strings.apiKeyPlaceholder}
                autoFocus
              />
            </div>
          )}

          {error && (
            <p className="error-text" style={{ margin: "0 0 12px" }}>
              {error}
            </p>
          )}
          <button
            className="btn-pill-primary"
            type="submit"
            disabled={
              busy ||
              (mode === "apikey" ? !apiKey.trim() : !username.trim() || !password)
            }
            style={{ width: "100%" }}
          >
            {mode === "register" ? <UserPlus size={15} /> : <Lock size={15} />}
            {mode === "register" ? (isBootstrap ? "Create admin account" : "Create account") : strings.unlockButton}
          </button>
        </form>
      </div>
    </>
  );
}
