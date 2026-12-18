import { afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch, BffClientError } from "./client";
import { normalizeTicketResponse } from "./types";

describe("Browser BFF client (SEC-54 & same-origin enforcement)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("refuses direct calls to external origins or FastAPI URLs", async () => {
    await expect(apiFetch("http://api:8000/v1/today")).rejects.toThrow(
      /must target \/api\/\*/i
    );
    await expect(apiFetch("https://evil.example/api/today")).rejects.toThrow(
      /must target \/api\/\*/i
    );
    await expect(apiFetch("/v1/today")).rejects.toThrow(
      /must target \/api\/\*/i
    );
  });

  it("attaches x-tr-request: 1 and same-origin credentials on BFF calls", async () => {
    const mockFetch = vi.fn(async () => {
      return new Response(JSON.stringify({ result: "recorded" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", mockFetch);

    const res = await apiFetch<{ result: string }>("/api/feedback", {
      method: "POST",
      body: { kind: "answer", target_id: 42, signal: "up" },
    });

    expect(res).toEqual({ result: "recorded" });
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [url, init] = mockFetch.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe("/api/feedback");
    expect(init.credentials).toBe("same-origin");
    const headers = init.headers as Headers;
    expect(headers.get("x-tr-request")).toBe("1");
    expect(headers.get("content-type")).toBe("application/json");
  });

  it("handles 204 No Content responses cleanly", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(null, { status: 204 }))
    );

    const res = await apiFetch("/api/jarvis/greeting", {
      method: "POST",
      body: { device: "mac" },
    });
    expect(res).toBeUndefined();
  });

  it("raises BffClientError with sanitized status and detail on HTTP errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: "Ticket expired" }), {
            status: 400,
            headers: { "Content-Type": "application/json" },
          })
      )
    );

    await expect(
      apiFetch("/api/tickets/confirm", { method: "POST", body: { token: "abc" } })
    ).rejects.toMatchObject({
      name: "BffClientError",
      status: 400,
      detail: "Ticket expired",
    } satisfies Partial<BffClientError>);
  });

  it("normalizes nested OpenAPI ticket responses cleanly", () => {
    const sampleToken = "a".repeat(32);
    const nested = normalizeTicketResponse({
      ticket: {
        id: 7,
        token: sampleToken,
        summary: "Release quarantined file report.pdf",
        expires_at: "2026-12-19T12:01:00Z",
      },
    });
    expect(nested).toEqual({
      token: sampleToken,
      summary: "Release quarantined file report.pdf",
      expiresAt: "2026-12-19T12:01:00Z",
    });

    expect(normalizeTicketResponse({})).toBeNull();
  });
});
