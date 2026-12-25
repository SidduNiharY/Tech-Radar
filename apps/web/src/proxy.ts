import { NextResponse } from "next/server";
import type { NextFetchEvent, NextRequest } from "next/server";
import {
  buildCsp,
  csrfOk,
  generateNonce,
  isAllowedHost,
  isDevIdentityBypassEnabled,
  isOwner,
  resolveAllowedHosts,
  resolveOwnerLogin,
  resolvePublicOrigin,
  securityHeaders,
} from "./lib/security";

function applySecurityHeaders(response: NextResponse, nonce: string): NextResponse {
  const headers = securityHeaders(nonce);
  for (const [key, value] of Object.entries(headers)) {
    response.headers.set(key, value);
  }
  response.headers.set("x-nonce", nonce);
  return response;
}

function jsonError(status: number, error: string, nonce: string): NextResponse {
  const response = new NextResponse(JSON.stringify({ error }), {
    status,
    headers: {
      "Content-Type": "application/json",
    },
  });
  return applySecurityHeaders(response, nonce);
}

/**
 * Core unified TechRadar Brain Security Proxy logic (SEC-27, SEC-28, SEC-29, SEC-51, SEC-54).
 *
 * Enforced on every request:
 * 1. Host header allowlist (TR_ALLOWED_HOSTS + localhost:3000 / 127.0.0.1:3000) -> 400 on foreign Host.
 * 2. Tailscale-User-Login === TR_OWNER_LOGIN -> 403 when missing, wrong, or unset in production.
 *    Dev bypass ONLY when NODE_ENV === "development" AND TR_DEV_BYPASS_IDENTITY === "1".
 * 3. Non-GET/HEAD requests to /api/* require Origin === TR_PUBLIC_ORIGIN AND x-tr-request: 1 -> 403 otherwise.
 * 4. Per-request cryptographic nonce (x-nonce) + strict Phase 4 CSP + security headers.
 */
export function handleProxy(
  request: NextRequest,
  env: Record<string, string | undefined> = process.env
): NextResponse {
  const nonce = generateNonce();

  // 1. Host allowlist (SEC-51)
  const host = request.headers.has("host")
    ? request.headers.get("host")
    : request.nextUrl?.host ?? null;
  const allowedHosts = resolveAllowedHosts(env);
  if (!isAllowedHost(host, allowedHosts)) {
    return jsonError(400, "Bad Request: Host not allowed", nonce);
  }

  // 2. Owner identity enforcement (SEC-27 / SEC-41)
  const ownerLogin = resolveOwnerLogin(env);
  const devBypass = isDevIdentityBypassEnabled(env);
  if (!devBypass && !isOwner(request.headers, ownerLogin)) {
    return jsonError(403, "Forbidden: Tailscale owner identity required", nonce);
  }

  // 3. CSRF enforcement on non-GET/HEAD /api/* routes (SEC-54)
  const pathname = request.nextUrl?.pathname ?? new URL(request.url).pathname;
  if (pathname === "/api" || pathname.startsWith("/api/")) {
    const publicOrigin = resolvePublicOrigin(env, host);
    if (!csrfOk(request.method, request.headers, publicOrigin)) {
      return jsonError(403, "Forbidden: CSRF validation failed", nonce);
    }
  }

  // 4. Forward x-nonce and Content-Security-Policy to Server Components so Next.js attaches
  //    the per-request nonce to every SSR hydration <script> tag, and attach all security headers.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("content-security-policy", buildCsp(nonce));
  if (devBypass && !requestHeaders.get("tailscale-user-login")) {
    requestHeaders.set("tailscale-user-login", ownerLogin || "dev@local");
  }

  const response = NextResponse.next({
    request: {
      headers: requestHeaders,
    },
  });

  return applySecurityHeaders(response, nonce);
}

/**
 * Next.js 16 Proxy entrypoint: Next.js invokes `proxy(request, event)` passing `NextFetchEvent`
 * as the 2nd argument. Always delegate to `handleProxy(request, process.env)` so `_event`
 * never shadows `process.env`.
 */
export function proxy(
  request: NextRequest,
  _event?: NextFetchEvent
): NextResponse {
  return handleProxy(request, process.env);
}

export default proxy;

export const config = {
  matcher: ["/:path*"],
};
