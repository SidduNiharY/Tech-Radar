/**
 * Server-only Backend-For-Frontend (BFF) API client.
 *
 * Security invariants (SEC-10, SEC-27, SEC-41, SEC-54, SEC-56):
 * - NEVER imported in browser bundles (runtime guard + node:fs import).
 * - Service token read from Docker secret file (`/run/secrets/api_service_token` or
 *   `TR_API_SERVICE_TOKEN_FILE`). Env fallback (`TR_API_SERVICE_TOKEN`) is strictly
 *   disabled in production; missing secret fails closed with HTTP 503.
 * - Sends `X-Service-Token`, `X-TR-User`, and (when present/valid) `X-TR-Session` to
 *   `TR_API_URL` (`http://api:8000`). Browser NEVER talks directly to FastAPI.
 * - Rejects any upstream path outside `/v1/` or containing path traversal segments.
 */

import { readFileSync } from "node:fs";
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { isDevIdentityBypassEnabled, resolveOwnerLogin } from "../security";

if (typeof window !== "undefined") {
  throw new Error("Server-only API client cannot be executed in browser context");
}

export const DEFAULT_TOKEN_FILE = "/run/secrets/api_service_token";
export const DEFAULT_API_URL = "http://api:8000";
export const DEFAULT_TIMEOUT_MS = 10_000;
export const MAX_UPLOAD_BYTES = 300 * 1024 * 1024; // 300 MB (Phase 4 Task 6c)

const WEB_SESSION_RE = /^[A-Za-z0-9_-]{16,64}$/;
const POSITIVE_INT_RE = /^[1-9]\d{0,17}$/;
const SLUG_RE = /^[a-z0-9-]{1,40}$/;

export class ApiConfigError extends Error {
  public readonly status = 503;

  constructor(message: string) {
    super(message);
    this.name = "ApiConfigError";
  }
}

export class ApiValidationError extends Error {
  public readonly status = 400;

  constructor(message: string) {
    super(message);
    this.name = "ApiValidationError";
  }
}

export function isValidDbId(id: string): boolean {
  return POSITIVE_INT_RE.test(id);
}

export function isValidSlug(slug: string): boolean {
  return SLUG_RE.test(slug);
}

export function resolveApiBaseUrl(
  env: Record<string, string | undefined> = process.env
): string {
  const raw = (env.TR_API_URL || env.API_BASE_URL || DEFAULT_API_URL).trim();
  return raw.replace(/\/+$/, "");
}

let cachedDefaultToken: { path: string; value: string } | null = null;

/**
 * Reads the FastAPI service token from file, failing closed in production.
 * Caches the default secret file in memory so Next.js does not re-open
 * `/run/secrets/api_service_token` on every BFF request.
 */
export function readServiceToken(
  env: Record<string, string | undefined> = process.env,
  readFile?: (path: string, encoding: BufferEncoding) => string
): string {
  const tokenPath = (env.TR_API_SERVICE_TOKEN_FILE || DEFAULT_TOKEN_FILE).trim();
  const useDefaultReader = readFile === undefined && env === process.env;
  if (useDefaultReader && cachedDefaultToken && cachedDefaultToken.path === tokenPath) {
    return cachedDefaultToken.value;
  }

  const reader = readFile ?? ((p: string, enc: BufferEncoding) => readFileSync(p, enc));
  try {
    const token = reader(tokenPath, "utf8").trim();
    if (token.length > 0) {
      if (useDefaultReader) {
        cachedDefaultToken = { path: tokenPath, value: token };
      }
      return token;
    }
  } catch {
    // Fall through to dev-only check below
  }

  if (env.NODE_ENV !== "production") {
    const devToken = (env.TR_API_SERVICE_TOKEN || "").trim();
    if (devToken.length > 0) {
      return devToken;
    }
  }

  throw new ApiConfigError("Backend service token is not configured");
}

/**
 * Validates that an upstream path targets `/v1/` cleanly without traversal or SSRF.
 */
export function assertSafeApiPath(path: string): string {
  if (!path.startsWith("/v1/")) {
    throw new ApiValidationError("Upstream path must start with /v1/");
  }
  const [pathname] = path.split("?");
  if (
    pathname.includes("..") ||
    pathname.includes("\\") ||
    pathname.includes("//") ||
    pathname.includes("\r") ||
    pathname.includes("\n")
  ) {
    throw new ApiValidationError("Invalid upstream path");
  }
  return path;
}

/**
 * Resolves the verified owner login to forward as `X-TR-User`.
 */
export function resolveCallerUser(
  request?: NextRequest | Request,
  env: Record<string, string | undefined> = process.env
): string {
  const configured = resolveOwnerLogin(env);
  const fromHeader = request?.headers.get("tailscale-user-login")?.trim();
  if (fromHeader) {
    return fromHeader;
  }
  if (configured) {
    return configured;
  }
  if (isDevIdentityBypassEnabled(env)) {
    return "dev@local";
  }
  throw new ApiConfigError("Owner identity is not configured");
}

/**
 * Sanitizes an uploaded filename to a safe basename encoded for `X-TR-Filename`.
 * Strips any directory traversal components (e.g. `../../etc/passwd.pdf` -> `passwd.pdf`).
 */
export function sanitizeUploadFilename(rawName: string): string {
  const normalized = rawName.replace(/\\/g, "/");
  const lastSegment = normalized.split("/").pop() ?? "";
  // Remove control characters and leading dots
  const cleaned = lastSegment
    .replace(/[\x00-\x1f\x7f]/g, "")
    .replace(/^\.+/, "")
    .trim();
  const safeName = cleaned || "upload.bin";
  // Percent-encode UTF-8 and enforce <= 255 byte header limit
  const encoded = encodeURIComponent(safeName);
  if (encoded.length <= 255) {
    return encoded;
  }
  // Preserve extension when truncating long filenames
  const dotIdx = safeName.lastIndexOf(".");
  const ext = dotIdx > 0 && safeName.length - dotIdx <= 16 ? safeName.slice(dotIdx) : "";
  const stemBudget = Math.max(1, 255 - encodeURIComponent(ext).length);
  let stem = safeName.slice(0, dotIdx > 0 ? dotIdx : safeName.length);
  while (encodeURIComponent(stem).length > stemBudget && stem.length > 1) {
    stem = stem.slice(0, -1);
  }
  return encodeURIComponent(stem + ext);
}

export interface UpstreamFetchOptions {
  method?: string;
  body?: BodyInit | ReadableStream<Uint8Array> | null;
  duplex?: "half";
  contentType?: string;
  extraHeaders?: Record<string, string>;
  timeoutMs?: number;
  signal?: AbortSignal;
  request?: NextRequest | Request;
  forwardSession?: boolean;
  env?: Record<string, string | undefined>;
  fetchImpl?: typeof fetch;
  readFile?: (path: string, encoding: BufferEncoding) => string;
}

/**
 * Executes an authenticated server-to-server call to FastAPI `/v1/*`.
 */
export async function upstreamFetch(
  path: string,
  options: UpstreamFetchOptions = {}
): Promise<Response> {
  const safePath = assertSafeApiPath(path);
  const env = options.env ?? process.env;
  const token = readServiceToken(env, options.readFile);
  const user = resolveCallerUser(options.request, env);
  const baseUrl = resolveApiBaseUrl(env);

  const headers = new Headers(options.extraHeaders);
  headers.set("X-Service-Token", token);
  headers.set("X-TR-User", user);

  if (options.contentType) {
    headers.set("Content-Type", options.contentType);
  }

  if (options.forwardSession && options.request) {
    const webSession = options.request.headers.get("x-tr-session")?.trim();
    if (webSession && WEB_SESSION_RE.test(webSession)) {
      headers.set("X-TR-Session", webSession);
    }
  }

  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const combinedSignal = options.signal
    ? AbortSignal.any([controller.signal, options.signal])
    : controller.signal;

  const fetchFn = options.fetchImpl ?? fetch;
  try {
    const init: RequestInit & { duplex?: "half" } = {
      method: options.method ?? "GET",
      headers,
      body: (options.body as BodyInit | null | undefined) ?? undefined,
      cache: "no-store",
      redirect: "error",
      signal: combinedSignal,
    };
    if (options.duplex) {
      init.duplex = options.duplex;
    }
    return await fetchFn(`${baseUrl}${safePath}`, init);
  } finally {
    clearTimeout(timer);
  }
}

export interface ProxyJsonOptions {
  method?: string;
  body?: unknown;
  forwardBody?: boolean;
  forwardSession?: boolean;
  timeoutMs?: number;
  env?: Record<string, string | undefined>;
  fetchImpl?: typeof fetch;
  readFile?: (path: string, encoding: BufferEncoding) => string;
}

/**
 * Proxies a JSON BFF route handler request to FastAPI `/v1/*`.
 */
export async function proxyJson(
  request: NextRequest,
  upstreamPath: string,
  options: ProxyJsonOptions = {}
): Promise<NextResponse> {
  const method = (options.method ?? request.method).toUpperCase();
  let payload: string | undefined;

  if (options.body !== undefined) {
    payload = JSON.stringify(options.body);
  } else if (options.forwardBody && method !== "GET" && method !== "HEAD") {
    const rawText = await request.text();
    if (rawText.length > 0) {
      payload = rawText;
    }
  }

  try {
    const upstream = await upstreamFetch(upstreamPath, {
      method,
      body: payload,
      contentType: payload !== undefined ? "application/json" : undefined,
      forwardSession: options.forwardSession,
      timeoutMs: options.timeoutMs,
      request,
      env: options.env,
      fetchImpl: options.fetchImpl,
      readFile: options.readFile,
    });

    if (upstream.status === 204) {
      return new NextResponse(null, { status: 204 });
    }

    const contentType = upstream.headers.get("content-type") ?? "application/json";
    const text = await upstream.text();

    if (contentType.includes("application/json")) {
      return new NextResponse(text || "{}", {
        status: upstream.status,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store",
        },
      });
    }

    return NextResponse.json(
      { error: text.slice(0, 300) || `Upstream error (${upstream.status})` },
      { status: upstream.status }
    );
  } catch (err) {
    if (err instanceof ApiConfigError) {
      return NextResponse.json({ error: err.message }, { status: 503 });
    }
    if (err instanceof ApiValidationError) {
      return NextResponse.json({ error: err.message }, { status: 400 });
    }
    const isAbort = err instanceof Error && err.name === "AbortError";
    return NextResponse.json(
      {
        error: isAbort
          ? "Backend API request timed out"
          : "Backend API is unreachable",
      },
      { status: isAbort ? 504 : 503 }
    );
  }
}

/**
 * Proxies a binary audio response (`audio/ogg`) from FastAPI `/v1/voice/*`.
 */
export async function proxyAudio(
  request: NextRequest,
  upstreamPath: string
): Promise<NextResponse> {
  try {
    const upstream = await upstreamFetch(upstreamPath, {
      method: "GET",
      request,
      timeoutMs: 15_000,
    });

    if (!upstream.ok) {
      return NextResponse.json(
        { error: "Audio not available" },
        { status: upstream.status }
      );
    }

    const buf = await upstream.arrayBuffer();
    return new NextResponse(buf, {
      status: 200,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "audio/ogg",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
      },
    });
  } catch (err) {
    if (err instanceof ApiConfigError) {
      return NextResponse.json({ error: err.message }, { status: 503 });
    }
    return NextResponse.json(
      { error: "Backend API is unreachable" },
      { status: 503 }
    );
  }
}
