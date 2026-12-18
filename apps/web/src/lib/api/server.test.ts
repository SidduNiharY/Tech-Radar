import { describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import {
  ApiConfigError,
  ApiValidationError,
  assertSafeApiPath,
  isValidDbId,
  isValidSlug,
  proxyJson,
  readServiceToken,
  sanitizeUploadFilename,
  upstreamFetch,
} from "./server";

describe("Server-only BFF client: secrets & fail-closed (SEC-10)", () => {
  it("fails closed in production when secret file is missing even if env token is set", () => {
    const missingFile = () => {
      throw new Error("ENOENT");
    };
    expect(() =>
      readServiceToken(
        {
          NODE_ENV: "production",
          TR_API_SERVICE_TOKEN: "should-never-be-used-in-prod",
        },
        missingFile
      )
    ).toThrow(ApiConfigError);
  });

  it("fails closed in production when secret file is empty whitespace", () => {
    expect(() =>
      readServiceToken(
        {
          NODE_ENV: "production",
          TR_API_SERVICE_TOKEN: "fallback",
        },
        () => "   \n  "
      )
    ).toThrow(ApiConfigError);
  });

  it("reads and trims service token from secret file in production", () => {
    const token = readServiceToken(
      {
        NODE_ENV: "production",
        TR_API_SERVICE_TOKEN_FILE: "/run/secrets/api_service_token",
      },
      (p) => {
        expect(p).toBe("/run/secrets/api_service_token");
        return "super-secret-token-value\n";
      }
    );
    expect(token).toBe("super-secret-token-value");
  });

  it("allows TR_API_SERVICE_TOKEN env fallback ONLY outside production", () => {
    const missingFile = () => {
      throw new Error("ENOENT");
    };
    expect(
      readServiceToken(
        {
          NODE_ENV: "development",
          TR_API_SERVICE_TOKEN: "dev-token",
        },
        missingFile
      )
    ).toBe("dev-token");
  });

  it("returns 503 JSON error from proxyJson when production secret is missing", async () => {
    const req = new NextRequest("https://brain.tailnet.ts.net/api/today", {
      headers: {
        "tailscale-user-login": "owner@tailnet.ts.net",
      },
    });
    const res = await proxyJson(req, "/v1/today", {
      env: {
        NODE_ENV: "production",
        TR_OWNER_LOGIN: "owner@tailnet.ts.net",
        TR_API_SERVICE_TOKEN: "ignored-in-prod",
      },
      readFile: () => {
        throw new Error("ENOENT");
      },
    });
    expect(res.status).toBe(503);
    const body = (await res.json()) as { error: string };
    expect(body.error).toContain("service token");
  });
});

describe("Server-only BFF client: path safety & headers", () => {
  it("enforces /v1/ prefix and rejects traversal", () => {
    expect(assertSafeApiPath("/v1/today")).toBe("/v1/today");
    expect(assertSafeApiPath("/v1/progress?week=2026-W45")).toBe(
      "/v1/progress?week=2026-W45"
    );
    expect(() => assertSafeApiPath("/healthz")).toThrow(ApiValidationError);
    expect(() => assertSafeApiPath("/v1/../admin")).toThrow(ApiValidationError);
    expect(() => assertSafeApiPath("http://evil.example/v1/today")).toThrow(
      ApiValidationError
    );
    expect(() => assertSafeApiPath("/v1//today")).toThrow(ApiValidationError);
  });

  it("validates numeric DB IDs and voice word slugs strictly", () => {
    expect(isValidDbId("42")).toBe(true);
    expect(isValidDbId("0")).toBe(false);
    expect(isValidDbId("-1")).toBe(false);
    expect(isValidDbId("12/../../secret")).toBe(false);
    expect(isValidSlug("pronunciation-1")).toBe(true);
    expect(isValidSlug("../etc/passwd")).toBe(false);
    expect(isValidSlug("UPPERCASE")).toBe(false);
  });

  it("sanitizes upload filenames against path traversal (Task 6c)", () => {
    expect(sanitizeUploadFilename("../../etc/passwd.pdf")).toBe("passwd.pdf");
    expect(sanitizeUploadFilename("..\\..\\windows\\system32\\cmd.exe")).toBe(
      "cmd.exe"
    );
    expect(sanitizeUploadFilename("...hidden.pdf")).toBe("hidden.pdf");
    expect(sanitizeUploadFilename("notes with spaces.pdf")).toBe(
      "notes%20with%20spaces.pdf"
    );
  });

  it("forwards X-Service-Token, X-TR-User, and valid X-TR-Session to TR_API_URL", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
    const req = new NextRequest("https://brain.tailnet.ts.net/api/quarantine", {
      method: "POST",
      headers: {
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-session": "0123456789abcdef0123456789abcdef",
      },
    });

    await upstreamFetch("/v1/tickets/confirm", {
      method: "POST",
      body: JSON.stringify({ token: "a".repeat(32) }),
      contentType: "application/json",
      forwardSession: true,
      request: req,
      env: {
        NODE_ENV: "production",
        TR_API_URL: "http://api:8000",
        TR_OWNER_LOGIN: "owner@tailnet.ts.net",
      },
      readFile: () => "secret-tok",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api:8000/v1/tickets/confirm");
    const headers = init.headers as Headers;
    expect(headers.get("X-Service-Token")).toBe("secret-tok");
    expect(headers.get("X-TR-User")).toBe("owner@tailnet.ts.net");
    expect(headers.get("X-TR-Session")).toBe("0123456789abcdef0123456789abcdef");
  });
});
