import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import defaultProxy, { config, proxy } from "./proxy";

const PROD_ENV: Record<string, string> = {
  NODE_ENV: "production",
  TR_ALLOWED_HOSTS: "brain.tailnet.ts.net",
  TR_OWNER_LOGIN: "owner@tailnet.ts.net",
  TR_PUBLIC_ORIGIN: "https://brain.tailnet.ts.net",
};

describe("Unified Security Proxy (Next.js 16 proxy.ts)", () => {
  it("exports unified default proxy handler matching all paths", () => {
    expect(defaultProxy).toBe(proxy);
    expect(config.matcher).toEqual(["/:path*"]);
  });

  it("returns 400 on foreign Host header (SEC-51)", () => {
    const req = new NextRequest("https://brain.tailnet.ts.net/today", {
      headers: {
        host: "evil.example",
        "tailscale-user-login": "owner@tailnet.ts.net",
      },
    });
    const res = proxy(req, PROD_ENV);
    expect(res.status).toBe(400);
    expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(res.headers.get("Content-Security-Policy")).toContain("frame-ancestors 'none'");
  });

  it("returns 403 when Tailscale-User-Login is missing or wrong (SEC-27)", () => {
    const missing = new NextRequest("https://brain.tailnet.ts.net/today", {
      headers: { host: "brain.tailnet.ts.net" },
    });
    expect(proxy(missing, PROD_ENV).status).toBe(403);

    const wrong = new NextRequest("https://brain.tailnet.ts.net/today", {
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "stranger@tailnet.ts.net",
      },
    });
    expect(proxy(wrong, PROD_ENV).status).toBe(403);
  });

  it("fails closed (403) in production when TR_OWNER_LOGIN is unset even if dev bypass flag is set", () => {
    const req = new NextRequest("https://brain.tailnet.ts.net/today", {
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "owner@tailnet.ts.net",
      },
    });
    const res = proxy(req, {
      NODE_ENV: "production",
      TR_ALLOWED_HOSTS: "brain.tailnet.ts.net",
      TR_DEV_BYPASS_IDENTITY: "1",
    });
    expect(res.status).toBe(403);
  });

  it("allows dev identity bypass ONLY when NODE_ENV=development and TR_DEV_BYPASS_IDENTITY=1", () => {
    const req = new NextRequest("http://localhost:3000/today", {
      headers: { host: "localhost:3000" },
    });
    const allowed = proxy(req, {
      NODE_ENV: "development",
      TR_DEV_BYPASS_IDENTITY: "1",
    });
    expect(allowed.status).toBe(200);

    const blockedWithoutFlag = proxy(req, {
      NODE_ENV: "development",
      TR_OWNER_LOGIN: "owner@tailnet.ts.net",
    });
    expect(blockedWithoutFlag.status).toBe(403);
  });

  it("rejects cross-site or headerless POST to /api/* with 403 (SEC-54)", () => {
    const crossSite = new NextRequest("https://brain.tailnet.ts.net/api/ask", {
      method: "POST",
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "owner@tailnet.ts.net",
        origin: "https://evil.example",
        "x-tr-request": "1",
      },
    });
    expect(proxy(crossSite, PROD_ENV).status).toBe(403);

    const missingHeader = new NextRequest("https://brain.tailnet.ts.net/api/ask", {
      method: "POST",
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "owner@tailnet.ts.net",
        origin: "https://brain.tailnet.ts.net",
      },
    });
    expect(proxy(missingHeader, PROD_ENV).status).toBe(403);

    const missingOrigin = new NextRequest("https://brain.tailnet.ts.net/api/ask", {
      method: "POST",
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-request": "1",
      },
    });
    expect(proxy(missingOrigin, PROD_ENV).status).toBe(403);
  });

  it("allows valid authenticated /api/* POST and GET with exact CSP nonce & headers", () => {
    const postReq = new NextRequest("https://brain.tailnet.ts.net/api/ask", {
      method: "POST",
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "OWNER@TAILNET.TS.NET",
        origin: "https://brain.tailnet.ts.net",
        "x-tr-request": "1",
      },
    });
    const postRes = proxy(postReq, PROD_ENV);
    expect(postRes.status).toBe(200);

    const nonce = postRes.headers.get("x-nonce");
    expect(nonce).toBeTruthy();
    expect(postRes.headers.get("x-middleware-request-x-nonce")).toBe(nonce);
    expect(postRes.headers.get("x-middleware-request-content-security-policy")).toContain(
      `'nonce-${nonce}'`
    );
    expect(postRes.headers.get("Content-Security-Policy")).toBe(
      `default-src 'self'; script-src 'self' 'nonce-${nonce}' 'strict-dynamic'; ` +
        `style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; ` +
        `connect-src 'self'; media-src 'self' blob:; worker-src 'self' blob:; ` +
        `frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'`
    );
    expect(postRes.headers.get("Referrer-Policy")).toBe("no-referrer");
    expect(postRes.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(postRes.headers.get("Permissions-Policy")).toBe(
      "microphone=(self), camera=(), geolocation=(), payment=(), usb=()"
    );
    expect(postRes.headers.get("Cross-Origin-Opener-Policy")).toBe("same-origin");
    expect(postRes.headers.get("Strict-Transport-Security")).toBe("max-age=31536000");

    // Second request must get a distinct cryptographic nonce
    const getReq = new NextRequest("https://brain.tailnet.ts.net/api/today", {
      method: "GET",
      headers: {
        host: "brain.tailnet.ts.net",
        "tailscale-user-login": "owner@tailnet.ts.net",
      },
    });
    const getRes = proxy(getReq, PROD_ENV);
    expect(getRes.status).toBe(200);
    expect(getRes.headers.get("x-nonce")).not.toBe(nonce);
  });
});
