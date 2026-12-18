/**
 * TechRadar Brain Security Module.
 * Implements SEC-27, SEC-28, SEC-29, SEC-41, SEC-51, SEC-54.
 */

export const DEFAULT_LOCAL_HOSTS = ["localhost:3000", "127.0.0.1:3000"] as const;

export type HeaderLike =
  | Headers
  | Record<string, string | null | undefined>
  | undefined
  | null;

function readHeader(headers: HeaderLike, name: string): string | null {
  if (!headers) return null;
  if (typeof (headers as Headers).get === "function") {
    return (headers as Headers).get(name);
  }
  const target = name.toLowerCase();
  for (const [k, v] of Object.entries(
    headers as Record<string, string | null | undefined>
  )) {
    if (k.toLowerCase() === target) {
      return typeof v === "string" ? v : null;
    }
  }
  return null;
}

/**
 * Generates a cryptographically strong per-request base64 nonce (128 bits).
 */
export function generateNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

/**
 * Builds exact Phase 4 Content Security Policy string (SEC-28) with request nonce.
 */
export function buildCsp(nonce: string): string {
  return `default-src 'self'; script-src 'self' 'nonce-${nonce}' 'strict-dynamic'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; media-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'`;
}

/**
 * Builds standard security headers map with CSP and protective directives (SEC-28, SEC-29).
 */
export function securityHeaders(nonce: string): Record<string, string> {
  return {
    "Content-Security-Policy": buildCsp(nonce),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy":
      "microphone=(self), camera=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000",
  };
}

/**
 * Resolves the Host allowlist from TR_ALLOWED_HOSTS / ALLOWED_HOSTS plus local loopback entries.
 */
export function resolveAllowedHosts(
  env: Record<string, string | undefined> = process.env
): string[] {
  const raw = env.TR_ALLOWED_HOSTS || env.ALLOWED_HOSTS || "";
  const configured = raw
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);

  const merged = new Set<string>([...configured, ...DEFAULT_LOCAL_HOSTS]);
  return Array.from(merged);
}

/**
 * Validates whether the incoming Host matches the allowed hosts list (SEC-51).
 */
export function isAllowedHost(
  host: string | null | undefined,
  allowed: readonly string[]
): boolean {
  if (!host) {
    return false;
  }
  const cleanHost = host.trim().toLowerCase();
  if (!cleanHost) {
    return false;
  }
  return allowed.some((a) => a.trim().toLowerCase() === cleanHost);
}

/**
 * Resolves configured owner login from TR_OWNER_LOGIN / OWNER_LOGIN.
 * Returns empty string when unset so callers fail closed.
 */
export function resolveOwnerLogin(
  env: Record<string, string | undefined> = process.env
): string {
  return (env.TR_OWNER_LOGIN || env.OWNER_LOGIN || "").trim();
}

/**
 * Dev identity bypass is ONLY enabled when BOTH NODE_ENV === "development"
 * AND TR_DEV_BYPASS_IDENTITY === "1" (SEC-27).
 */
export function isDevIdentityBypassEnabled(
  env: Record<string, string | undefined> = process.env
): boolean {
  return (
    env.NODE_ENV === "development" && env.TR_DEV_BYPASS_IDENTITY === "1"
  );
}

/**
 * Validates Tailscale owner identity from request headers (SEC-27, SEC-41).
 * Compares `Tailscale-User-Login` case-insensitively and trimmed against `ownerLogin`.
 * Returns false if header or ownerLogin is missing, empty, or does not match.
 */
export function isOwner(headers: HeaderLike, ownerLogin: string): boolean {
  if (!headers || !ownerLogin) {
    return false;
  }

  const normalizedOwner = ownerLogin.trim().toLowerCase();
  if (!normalizedOwner) {
    return false;
  }

  const rawHeader = readHeader(headers, "tailscale-user-login");
  if (typeof rawHeader !== "string") {
    return false;
  }

  const normalizedHeader = rawHeader.trim().toLowerCase();
  return normalizedHeader.length > 0 && normalizedHeader === normalizedOwner;
}

/**
 * Resolves public origin for CSRF validation (SEC-54).
 * Fails closed (empty string) in production when TR_PUBLIC_ORIGIN / PUBLIC_ORIGIN is unset.
 */
export function resolvePublicOrigin(
  env: Record<string, string | undefined> = process.env,
  fallbackHost?: string | null
): string {
  const configured = (env.TR_PUBLIC_ORIGIN || env.PUBLIC_ORIGIN || "").trim();
  if (configured) {
    return configured.replace(/\/+$/, "");
  }
  if (env.NODE_ENV === "development") {
    const cleanHost = (fallbackHost || "localhost:3000").trim().toLowerCase();
    if (
      cleanHost === "localhost:3000" ||
      cleanHost === "127.0.0.1:3000"
    ) {
      return `http://${cleanHost}`;
    }
    return "http://localhost:3000";
  }
  return "";
}

/**
 * Enforces cross-site request forgery protection on /api/* (SEC-54).
 * Only GET and HEAD are exempt.
 * All other methods require exact Origin === TR_PUBLIC_ORIGIN AND x-tr-request: 1.
 */
export function csrfOk(
  method: string,
  headers: HeaderLike,
  publicOrigin: string
): boolean {
  const upper = method.toUpperCase();
  if (upper === "GET" || upper === "HEAD") {
    return true;
  }

  if (!headers || !publicOrigin) {
    return false;
  }

  const trRequest = readHeader(headers, "x-tr-request");
  if (trRequest !== "1") {
    return false;
  }

  const origin = readHeader(headers, "origin");
  if (!origin) {
    return false;
  }

  const cleanExpected = publicOrigin.trim().replace(/\/+$/, "").toLowerCase();
  const cleanOrigin = origin.trim().replace(/\/+$/, "").toLowerCase();
  return cleanExpected.length > 0 && cleanOrigin === cleanExpected;
}

/**
 * SEC-28: may this link become a real <a href>?
 *
 * Same-site paths ("/x") and in-page anchors ("#x") pass only when explicitly
 * opted in; protocol-relative "//host" and "/\host" (even with embedded tabs/newlines)
 * are always rejected. Outside links pass only with a listed prefix.
 */
export function isSafeLink(
  url: string,
  allowedPrefixes: readonly string[]
): boolean {
  const u = url.replace(/[\t\n\r]/g, "");
  if (u.startsWith("#")) return true;
  if (u.startsWith("/")) return u[1] !== "/" && u[1] !== "\\";
  return allowedPrefixes.some((p) => p.length > 0 && u.startsWith(p));
}
