import { useEffect, useState } from "react";
import { BrandMeta } from "../api/client";

const MULTI_PART_SUFFIXES = new Set([
  "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp", "ed.jp", "gr.jp", "lg.jp",
  "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk",
  "com.au", "net.au", "org.au", "co.nz",
  "com.br", "com.mx", "co.kr", "com.cn", "co.in", "com.sg", "co.za", "com.tr"
]);

const FALLBACK_COLORS = ["#4a6fa5", "#6c5b9e", "#8c6244", "#3d7a74", "#8a4d6c", "#4b6296"];

export function extractRootDomain(email: string): string {
  const s = (email || "").trim().toLowerCase();
  const domain = s.includes("@") ? s.split("@").pop() || "" : s;
  const parts = domain.replace(/^\.+|\.+$/g, "").split(".").filter(Boolean);
  if (parts.length <= 2) return parts.join(".");
  const lastTwo = parts.slice(-2).join(".");
  if (MULTI_PART_SUFFIXES.has(lastTwo) && parts.length >= 3) {
    return parts.slice(-3).join(".");
  }
  return lastTwo;
}

function hashColor(str: string): string {
  let h = 0;
  for (let i = 0; i < str.length; i++) {
    h = (h * 31 + str.charCodeAt(i)) | 0;
  }
  return FALLBACK_COLORS[Math.abs(h) % FALLBACK_COLORS.length];
}

function fallbackInitials(name: string, email: string): string {
  const src = (name || email || "?").trim().replace(/^["'<]+/, "");
  if (!src) return "?";
  const words = src.split(/\s+/).filter(Boolean);
  if (words.length >= 2 && /^[A-Za-z0-9]/.test(words[0]) && /^[A-Za-z0-9]/.test(words[1])) {
    return (words[0][0] + words[1][0]).toUpperCase();
  }
  return src[0].toUpperCase();
}

interface SenderAvatarProps {
  fromEmail: string;
  fromName: string;
  brands: Record<string, BrandMeta>;
  cachedSources: Record<string, { source: "bimi" | "favicon"; has_vmc: boolean }>;
  missingDomains?: Set<string>;
  logosEnabled: boolean;
  faviconFallback: boolean;
  size?: number;
}

export function SenderAvatar({
  fromEmail,
  fromName,
  brands,
  cachedSources,
  missingDomains,
  logosEnabled,
  faviconFallback,
  size = 38
}: SenderAvatarProps) {
  const root = extractRootDomain(fromEmail);
  const brand = root ? brands[root] : undefined;
  const cached = root ? cachedSources[root] : undefined;
  const isKnownMissing = Boolean(root && missingDomains?.has(root));
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const src =
    logosEnabled && root && root.includes(".") && (Boolean(cached) || !isKnownMissing)
      ? `/api/v1/logos/${encodeURIComponent(root)}?favicon=${faviconFallback}`
      : null;

  useEffect(() => {
    setFailed(false);
    setLoaded(false);
  }, [src, Boolean(cached)]);

  const bg = brand?.color || hashColor(root || fromEmail || fromName);
  const label = brand?.initials || fallbackInitials(fromName, fromEmail);
  const isBimi = loaded && cached?.source === "bimi";

  return (
    <div
      className="sender-avatar-wrap"
      style={{ width: size, height: size }}
      title={brand ? `${brand.name} (${root})` : root || fromEmail}
    >
      <div
        className="sender-avatar"
        style={{
          width: "100%",
          height: "100%",
          background: loaded && !failed ? "#ffffff" : bg,
          fontSize: label.length > 1 ? Math.round(size * 0.34) : Math.round(size * 0.42)
        }}
      >
        {(!loaded || failed) && <span>{label}</span>}
        {src && !failed && (
          <img
            src={src}
            alt={brand?.name || fromName || root}
            loading="lazy"
            onLoad={() => setLoaded(true)}
            onError={() => setFailed(true)}
            style={{
              opacity: loaded ? 1 : 0,
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
              objectPosition: "center",
              padding: 0
            }}
          />
        )}
      </div>
      {isBimi && <span className="avatar-verified-dot" aria-label="BIMI" />}
    </div>
  );
}
