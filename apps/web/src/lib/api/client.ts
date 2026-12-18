/**
 * Browser-side BFF API helper.
 *
 * Talks EXCLUSIVELY to same-origin `/api/*` routes.
 * Automatically attaches:
 * - `x-tr-request: 1` (CSRF header required by SEC-54)
 * - `x-tr-session: <32-hex>` (per-tab session ID for SEC-56 confirmation tickets)
 */

const SESSION_STORAGE_KEY = "techradar_tab_session_id";

export function getTabSessionId(): string {
  if (typeof window === "undefined") {
    return "";
  }
  try {
    const existing = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (existing && /^[A-Za-z0-9_-]{16,64}$/.test(existing)) {
      return existing;
    }
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    const id = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, id);
    return id;
  } catch {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  }
}

export class BffClientError extends Error {
  public readonly status: number;
  public readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "BffClientError";
    this.status = status;
    this.detail = detail;
  }
}

export interface ApiFetchOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  rawBody?: BodyInit;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

function extractErrorDetail(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object") {
    const rec = payload as Record<string, unknown>;
    if (typeof rec.detail === "string" && rec.detail.trim()) return rec.detail;
    if (typeof rec.error === "string" && rec.error.trim()) return rec.error;
    if (typeof rec.message === "string" && rec.message.trim()) return rec.message;
  }
  return fallback;
}

/**
 * Performs a same-origin BFF fetch to `/api/*` and returns parsed JSON (or undefined on 204).
 */
export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {}
): Promise<T> {
  if (!path.startsWith("/api/")) {
    throw new BffClientError(400, "Client requests must target /api/*");
  }

  const method = options.method ?? "GET";
  const headers = new Headers(options.headers);
  headers.set("x-tr-request", "1");

  const sessionId = getTabSessionId();
  if (sessionId) {
    headers.set("x-tr-session", sessionId);
  }

  let body: BodyInit | undefined;
  if (options.rawBody !== undefined) {
    body = options.rawBody;
  } else if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.body);
  }

  const response = await fetch(path, {
    method,
    headers,
    body,
    credentials: "same-origin",
    signal: options.signal,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  let parsed: unknown = null;
  if (contentType.includes("application/json")) {
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
  } else {
    const text = await response.text();
    parsed = text ? { error: text } : null;
  }

  if (!response.ok) {
    throw new BffClientError(
      response.status,
      extractErrorDetail(parsed, `Request failed (${response.status})`)
    );
  }

  return parsed as T;
}
