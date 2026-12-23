import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import {
  ApiConfigError,
  MAX_UPLOAD_BYTES,
  sanitizeUploadFilename,
  upstreamFetch,
} from "./server";

const MAX_FILENAME_HEADER_BYTES = 255;
const UPLOAD_STREAM_TIMEOUT_MS = 300_000;

export interface ForwardLibraryUploadDeps {
  maxBytes?: number;
  env?: Record<string, string | undefined>;
  fetchImpl?: typeof fetch;
  readFile?: (path: string, encoding: BufferEncoding) => string;
}

interface StreamCounterState {
  totalBytes: number;
  tooLarge: boolean;
  empty: boolean;
}

function hasControlChars(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) {
      return true;
    }
  }
  return false;
}

/**
 * Wraps an incoming `ReadableStream<Uint8Array>` with a streaming byte-counter
 * that aborts immediately if total bytes exceed `maxBytes` or if 0 bytes arrive,
 * without buffering the full file in `web`'s 512 MB container memory (SEC-57, D48).
 */
export function createBoundedUploadStream(
  source: ReadableStream<Uint8Array>,
  maxBytes: number,
  state: StreamCounterState,
  abortController: AbortController
): ReadableStream<Uint8Array> {
  const reader = source.getReader();

  return new ReadableStream<Uint8Array>({
    async pull(controller) {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          if (state.totalBytes === 0) {
            state.empty = true;
            const err = new Error("File is empty");
            abortController.abort(err);
            controller.error(err);
            return;
          }
          controller.close();
          return;
        }

        if (!value || value.byteLength === 0) {
          continue;
        }

        state.totalBytes += value.byteLength;
        if (state.totalBytes > maxBytes) {
          state.tooLarge = true;
          await reader.cancel("Upload exceeds maximum size limit").catch(() => undefined);
          const err = new Error("File exceeds 300 MB upload limit");
          abortController.abort(err);
          controller.error(err);
          return;
        }

        controller.enqueue(value);
        return;
      }
    },
    async cancel(reason) {
      await reader.cancel(reason).catch(() => undefined);
    },
  });
}

/**
 * Validates and streams a raw binary library upload to FastAPI `POST /v1/library/uploads`
 * using `duplex: "half"` and strict `415` multipart refusal (SEC-57, D48).
 */
export async function forwardLibraryUploadStream(
  request: NextRequest | Request,
  deps: ForwardLibraryUploadDeps = {}
): Promise<NextResponse> {
  const maxBytes = deps.maxBytes ?? MAX_UPLOAD_BYTES;
  const contentType = (request.headers.get("content-type") ?? "").trim().toLowerCase();

  // SEC-57 / D48: strictly refuse multipart/form-data so Next.js never buffers multipart bodies.
  if (contentType.startsWith("multipart/")) {
    await request.body?.cancel().catch(() => undefined);
    return NextResponse.json(
      { error: "Unsupported media type; send raw file bytes with X-TR-Filename" },
      { status: 415 }
    );
  }

  const headerName = request.headers.get("x-tr-filename") ?? "";
  if (!headerName.trim()) {
    await request.body?.cancel().catch(() => undefined);
    return NextResponse.json(
      { error: "Missing X-TR-Filename header" },
      { status: 400 }
    );
  }

  if (new TextEncoder().encode(headerName).byteLength > MAX_FILENAME_HEADER_BYTES) {
    await request.body?.cancel().catch(() => undefined);
    return NextResponse.json(
      { error: "X-TR-Filename header exceeds 255 bytes" },
      { status: 400 }
    );
  }

  if (hasControlChars(headerName)) {
    await request.body?.cancel().catch(() => undefined);
    return NextResponse.json(
      { error: "Invalid X-TR-Filename header" },
      { status: 400 }
    );
  }

  let rawFilename: string;
  try {
    rawFilename = decodeURIComponent(headerName);
  } catch {
    await request.body?.cancel().catch(() => undefined);
    return NextResponse.json(
      { error: "Invalid percent-encoding in X-TR-Filename" },
      { status: 400 }
    );
  }

  if (!rawFilename.trim() || hasControlChars(rawFilename)) {
    await request.body?.cancel().catch(() => undefined);
    return NextResponse.json(
      { error: "Invalid X-TR-Filename header" },
      { status: 400 }
    );
  }

  const rawContentLength = request.headers.get("content-length");
  if (rawContentLength !== null && rawContentLength.trim() !== "") {
    const trimmedLen = rawContentLength.trim();
    if (!/^\d+$/.test(trimmedLen)) {
      await request.body?.cancel().catch(() => undefined);
      return NextResponse.json(
        { error: "Invalid Content-Length header" },
        { status: 400 }
      );
    }
    const contentLength = Number(trimmedLen);
    if (!Number.isSafeInteger(contentLength) || contentLength > maxBytes) {
      await request.body?.cancel().catch(() => undefined);
      return NextResponse.json(
        { error: "File exceeds 300 MB upload limit" },
        { status: 413 }
      );
    }
    if (contentLength === 0) {
      await request.body?.cancel().catch(() => undefined);
      return NextResponse.json({ error: "File is empty" }, { status: 400 });
    }
  }

  if (!request.body) {
    return NextResponse.json({ error: "File is empty" }, { status: 400 });
  }

  const safeHeaderFilename = sanitizeUploadFilename(rawFilename);
  const state: StreamCounterState = {
    totalBytes: 0,
    tooLarge: false,
    empty: false,
  };
  const streamAbort = new AbortController();
  const boundedBody = createBoundedUploadStream(
    request.body,
    maxBytes,
    state,
    streamAbort
  );

  try {
    const upstream = await upstreamFetch("/v1/library/uploads", {
      method: "POST",
      body: boundedBody,
      duplex: "half",
      contentType: "application/octet-stream",
      extraHeaders: {
        "X-TR-Filename": safeHeaderFilename,
      },
      timeoutMs: UPLOAD_STREAM_TIMEOUT_MS,
      signal: streamAbort.signal,
      request,
      env: deps.env,
      fetchImpl: deps.fetchImpl,
      readFile: deps.readFile,
    });

    if (state.tooLarge) {
      return NextResponse.json(
        { error: "File exceeds 300 MB upload limit" },
        { status: 413 }
      );
    }
    if (state.empty) {
      return NextResponse.json({ error: "File is empty" }, { status: 400 });
    }

    const text = await upstream.text();
    const resType = upstream.headers.get("content-type") ?? "application/json";
    if (resType.includes("application/json")) {
      return new NextResponse(text || "{}", {
        status: upstream.status,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store",
        },
      });
    }
    return NextResponse.json(
      { error: text.slice(0, 300) || `Upload failed (${upstream.status})` },
      { status: upstream.status }
    );
  } catch (err) {
    if (state.tooLarge) {
      return NextResponse.json(
        { error: "File exceeds 300 MB upload limit" },
        { status: 413 }
      );
    }
    if (state.empty) {
      return NextResponse.json({ error: "File is empty" }, { status: 400 });
    }
    if (err instanceof ApiConfigError) {
      return NextResponse.json({ error: err.message }, { status: 503 });
    }
    const isAbort = err instanceof Error && err.name === "AbortError";
    return NextResponse.json(
      {
        error: isAbort
          ? "Backend API upload timed out"
          : "Backend API is unreachable",
      },
      { status: isAbort ? 504 : 503 }
    );
  }
}
