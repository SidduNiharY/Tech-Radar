import { describe, expect, it } from "vitest";
import {
  buildCsp,
  csrfOk,
  generateNonce,
  isAllowedHost,
  isDevIdentityBypassEnabled,
  isOwner,
  isSafeLink,
  resolveAllowedHosts,
  resolveOwnerLogin,
  resolvePublicOrigin,
  securityHeaders,
} from "./security";

describe("buildCsp", () => {
  it("injects nonce and exact Phase 4 spec directives", () => {
    const csp = buildCsp("test-nonce-abc-123");
    const expected =
      "default-src 'self'; script-src 'self' 'nonce-test-nonce-abc-123' 'strict-dynamic'; " +
      "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; " +
      "connect-src 'self'; media-src 'self' blob:; worker-src 'self' blob:; " +
      "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'";
    expect(csp).toBe(expected);
  });

  it("generates unique cryptographic nonces", () => {
    const a = generateNonce();
    const b = generateNonce();
    expect(a.length).toBeGreaterThanOrEqual(20);
    expect(a).not.toBe(b);
  });
});

describe("securityHeaders", () => {
  it("includes exact required security headers", () => {
    const headers = securityHeaders("sample-nonce");
    expect(headers["Content-Security-Policy"]).toBe(buildCsp("sample-nonce"));
    expect(headers["Referrer-Policy"]).toBe("no-referrer");
    expect(headers["X-Content-Type-Options"]).toBe("nosniff");
    expect(headers["Permissions-Policy"]).toBe(
      "microphone=(self), camera=(), geolocation=(), payment=(), usb=()"
    );
    expect(headers["Cross-Origin-Opener-Policy"]).toBe("same-origin");
    expect(headers["Strict-Transport-Security"]).toBe("max-age=31536000");
  });
});

describe("isOwner (SEC-27 / SEC-41)", () => {
  it("matches owner case-insensitively and trimmed with Headers instance", () => {
    const headers = new Headers({
      "tailscale-user-login": "Me@Example.com ",
    });
    expect(isOwner(headers, "me@example.com")).toBe(true);
  });

  it("matches owner case-insensitively and trimmed with Record", () => {
    const headers = {
      "Tailscale-User-Login": "  OWNER@EXAMPLE.COM  ",
    };
    expect(isOwner(headers, "owner@example.com")).toBe(true);
  });

  it("rejects mismatched, missing, or empty identity", () => {
    expect(
      isOwner(new Headers({ "tailscale-user-login": "attacker@evil.com" }), "owner@example.com")
    ).toBe(false);
    expect(isOwner(new Headers(), "owner@example.com")).toBe(false);
    expect(isOwner(null, "owner@example.com")).toBe(false);
    expect(isOwner(undefined, "owner@example.com")).toBe(false);
    expect(isOwner(new Headers({ "tailscale-user-login": "owner@example.com" }), "")).toBe(false);
    expect(isOwner(new Headers({ "tailscale-user-login": "   " }), "owner@example.com")).toBe(false);
  });

  it("fails closed when TR_OWNER_LOGIN is unset", () => {
    expect(resolveOwnerLogin({})).toBe("");
    expect(resolveOwnerLogin({ TR_OWNER_LOGIN: "me@tailnet.example" })).toBe(
      "me@tailnet.example"
    );
    expect(resolveOwnerLogin({ OWNER_LOGIN: "fallback@tailnet.example" })).toBe(
      "fallback@tailnet.example"
    );
  });

  it("enables dev bypass ONLY when NODE_ENV=development and TR_DEV_BYPASS_IDENTITY=1", () => {
    expect(
      isDevIdentityBypassEnabled({
        NODE_ENV: "development",
        TR_DEV_BYPASS_IDENTITY: "1",
      })
    ).toBe(true);
    expect(
      isDevIdentityBypassEnabled({
        NODE_ENV: "production",
        TR_DEV_BYPASS_IDENTITY: "1",
      })
    ).toBe(false);
    expect(
      isDevIdentityBypassEnabled({
        NODE_ENV: "test",
        TR_DEV_BYPASS_IDENTITY: "1",
      })
    ).toBe(false);
    expect(
      isDevIdentityBypassEnabled({
        NODE_ENV: "development",
        TR_DEV_BYPASS_IDENTITY: "0",
      })
    ).toBe(false);
  });
});

describe("isAllowedHost (SEC-51)", () => {
  const allowed = ["brain.tailnet.ts.net", "127.0.0.1:3000", "localhost:3000"];

  it("accepts allowed hosts case-insensitively", () => {
    expect(isAllowedHost("brain.tailnet.ts.net", allowed)).toBe(true);
    expect(isAllowedHost("BRAIN.TAILNET.TS.NET", allowed)).toBe(true);
    expect(isAllowedHost("127.0.0.1:3000", allowed)).toBe(true);
    expect(isAllowedHost("localhost:3000", allowed)).toBe(true);
  });

  it("rejects disallowed or missing hosts", () => {
    expect(isAllowedHost("evil.example", allowed)).toBe(false);
    expect(isAllowedHost("evil.example:3000", allowed)).toBe(false);
    expect(isAllowedHost(null, allowed)).toBe(false);
    expect(isAllowedHost("", allowed)).toBe(false);
  });

  it("resolves TR_ALLOWED_HOSTS with local defaults", () => {
    const hosts = resolveAllowedHosts({
      TR_ALLOWED_HOSTS: "brain.tailnet.ts.net, radar.ts.net",
    });
    expect(hosts).toContain("brain.tailnet.ts.net");
    expect(hosts).toContain("radar.ts.net");
    expect(hosts).toContain("localhost:3000");
    expect(hosts).toContain("127.0.0.1:3000");
  });
});

describe("csrfOk (SEC-54)", () => {
  const publicOrigin = "https://brain.tailnet.ts.net";

  it("permits GET and HEAD without origin check", () => {
    expect(csrfOk("GET", new Headers(), publicOrigin)).toBe(true);
    expect(csrfOk("HEAD", new Headers(), publicOrigin)).toBe(true);
  });

  it("permits mutating requests with exact Origin and x-tr-request: 1", () => {
    const headers = new Headers({
      "x-tr-request": "1",
      origin: "https://brain.tailnet.ts.net",
    });
    expect(csrfOk("POST", headers, publicOrigin)).toBe(true);
    expect(csrfOk("PUT", headers, publicOrigin)).toBe(true);
    expect(csrfOk("PATCH", headers, publicOrigin)).toBe(true);
    expect(csrfOk("DELETE", headers, publicOrigin)).toBe(true);
  });

  it("rejects mutating requests missing Origin even if Referer is present", () => {
    const headers = new Headers({
      "x-tr-request": "1",
      referer: "https://brain.tailnet.ts.net/ask",
    });
    expect(csrfOk("POST", headers, publicOrigin)).toBe(false);
  });

  it("rejects non-GET/HEAD requests missing x-tr-request or from untrusted origin", () => {
    expect(
      csrfOk("POST", new Headers({ origin: publicOrigin }), publicOrigin)
    ).toBe(false);
    expect(
      csrfOk(
        "POST",
        new Headers({ "x-tr-request": "1", origin: "https://evil.example" }),
        publicOrigin
      )
    ).toBe(false);
    expect(
      csrfOk(
        "OPTIONS",
        new Headers({ origin: "https://evil.example" }),
        publicOrigin
      )
    ).toBe(false);
    expect(
      csrfOk(
        "POST",
        new Headers({ "x-tr-request": "1", origin: publicOrigin }),
        ""
      )
    ).toBe(false);
  });

  it("fails closed for resolvePublicOrigin in production when unset", () => {
    expect(resolvePublicOrigin({ NODE_ENV: "production" })).toBe("");
    expect(
      resolvePublicOrigin({
        NODE_ENV: "production",
        TR_PUBLIC_ORIGIN: "https://brain.tailnet.ts.net/",
      })
    ).toBe("https://brain.tailnet.ts.net");
  });
});

describe("isSafeLink (SEC-28)", () => {
  it("allows same-site paths and in-page anchors", () => {
    for (const url of ["/notes/a", "/", "#cite-1"]) {
      expect(isSafeLink(url, [])).toBe(true);
    }
  });

  it("blocks links that leave the site", () => {
    for (const url of [
      "//evil.example",
      "/\\evil.example",
      "/\t/evil.example",
      "/\n/evil.example",
      "https://evil.example",
      "javascript:alert(1)",
      " //evil.example",
      "",
    ]) {
      expect(isSafeLink(url, [])).toBe(false);
    }
  });

  it("allows only listed prefixes for outside links", () => {
    expect(
      isSafeLink("https://docs.example/a", ["https://docs.example/"])
    ).toBe(true);
    expect(
      isSafeLink("https://docs.example.evil/a", ["https://docs.example/"])
    ).toBe(false);
  });
});
