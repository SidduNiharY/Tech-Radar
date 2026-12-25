import { describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import nextConfig from "../../../../../next.config.mjs";
import { MAX_UPLOAD_BYTES } from "@/lib/api/server";
import { forwardLibraryUploadStream } from "@/lib/api/upload-stream";
import { POST } from "./route";

const TEST_ENV: Record<string, string> = {
  NODE_ENV: "production",
  TR_API_URL: "http://api:8000",
  TR_OWNER_LOGIN: "owner@tailnet.ts.net",
};

function makeChunkStream(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  let idx = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (idx >= chunks.length) {
        controller.close();
        return;
      }
      controller.enqueue(chunks[idx]);
      idx += 1;
    },
  });
}

async function drainBodyStream(body: BodyInit | null | undefined): Promise<number> {
  if (!body || !(body instanceof ReadableStream)) {
    throw new Error("Expected upstream fetch body to be a ReadableStream");
  }
  const reader = (body as ReadableStream<Uint8Array>).getReader();
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) total += value.byteLength;
  }
  return total;
}

describe("Streaming Library Uploads BFF (SEC-57, D48, >10 MB tuning)", () => {
  it("configures experimental.proxyClientMaxBodySize to 300mb in next.config.mjs", () => {
    expect(nextConfig.experimental?.proxyClientMaxBodySize).toBe("300mb");
  });

  it("strictly refuses multipart/form-data uploads with 415 without buffering or calling upstream", async () => {
    const fetchMock = vi.fn();
    const req = new NextRequest("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "multipart/form-data; boundary=----TestBoundary",
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-filename": "book.pdf",
      },
      body: "------TestBoundary--",
    });

    const res = await forwardLibraryUploadStream(req, {
      env: TEST_ENV,
      readFile: () => "service-secret",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    expect(res.status).toBe(415);
    const json = (await res.json()) as { error: string };
    expect(json.error).toMatch(/raw file bytes with X-TR-Filename/i);
    expect(fetchMock).not.toHaveBeenCalled();

    // Also verify the Next.js route POST export directly
    const routeReq = new NextRequest("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "multipart/form-data; boundary=----RouteBoundary",
        "tailscale-user-login": "owner@tailnet.ts.net",
      },
      body: "------RouteBoundary--",
    });
    const routeRes = await POST(routeReq);
    expect(routeRes.status).toBe(415);
  });

  it("rejects missing or traversal-only/invalid X-TR-Filename with 400", async () => {
    const fetchMock = vi.fn();
    const req = new NextRequest("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "application/octet-stream",
        "tailscale-user-login": "owner@tailnet.ts.net",
      },
      body: new Uint8Array([0x25, 0x50, 0x44, 0x46]),
    });

    const res = await forwardLibraryUploadStream(req, {
      env: TEST_ENV,
      readFile: () => "service-secret",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });
    expect(res.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("streams >10 MB payload cleanly with duplex:'half' without ArrayBuffer buffering", async () => {
    // 3 x 4 MB chunks = 12 MB (> Next.js default 10 MB proxy cap)
    const fourMb = new Uint8Array(4 * 1024 * 1024);
    fourMb[0] = 0x25; // '%'
    const stream = makeChunkStream([fourMb, fourMb, fourMb]);

    let receivedBytes = 0;
    let capturedDuplex: string | undefined;
    let capturedFilename: string | null = null;
    let capturedToken: string | null = null;

    const fetchMock = vi.fn(async (_url: string, init?: RequestInit & { duplex?: string }) => {
      capturedDuplex = init?.duplex;
      const headers = init?.headers as Headers;
      capturedFilename = headers.get("X-TR-Filename");
      capturedToken = headers.get("X-Service-Token");
      receivedBytes = await drainBodyStream(init?.body);
      return new Response(
        JSON.stringify({
          name: "Indian Economy.pdf",
          size_bytes: receivedBytes,
          queued: true,
        }),
        {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }
      );
    });

    const req = new Request("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "application/octet-stream",
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-filename": encodeURIComponent("../../Indian Economy.pdf"),
      },
      body: stream,
      // @ts-expect-error Node fetch duplex option for streaming Request construction
      duplex: "half",
    });

    const res = await forwardLibraryUploadStream(req, {
      env: TEST_ENV,
      readFile: () => "service-secret",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    expect(res.status).toBe(201);
    expect(capturedDuplex).toBe("half");
    expect(capturedFilename).toBe("Indian%20Economy.pdf");
    expect(capturedToken).toBe("service-secret");
    expect(receivedBytes).toBe(12 * 1024 * 1024);
    const payload = (await res.json()) as { name: string; size_bytes: number; queued: boolean };
    expect(payload).toEqual({
      name: "Indian Economy.pdf",
      size_bytes: 12 * 1024 * 1024,
      queued: true,
    });
  });

  it("rejects declared Content-Length > 300 MB immediately with 413 without calling upstream", async () => {
    const fetchMock = vi.fn();
    const req = new Request("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "application/octet-stream",
        "content-length": String(MAX_UPLOAD_BYTES + 1),
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-filename": "huge.pdf",
      },
      body: makeChunkStream([new Uint8Array([1, 2, 3])]),
      // @ts-expect-error Node fetch duplex option
      duplex: "half",
    });

    const res = await forwardLibraryUploadStream(req, {
      env: TEST_ENV,
      readFile: () => "service-secret",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    expect(res.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("aborts mid-stream with 413 when chunked upload exceeds 300 MB cap without Content-Length", async () => {
    // Reuse a single 16 MB chunk 19 times = 304 MB > 300 MB without allocating 304 MB of RAM
    const sixteenMb = new Uint8Array(16 * 1024 * 1024);
    let pulledChunks = 0;
    const oversizedStream = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (pulledChunks >= 25) {
          controller.close();
          return;
        }
        pulledChunks += 1;
        controller.enqueue(sixteenMb);
      },
    });

    let forwardedToUpstreamBytes = 0;
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      const reader = (init?.body as ReadableStream<Uint8Array>).getReader();
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) forwardedToUpstreamBytes += value.byteLength;
      }
      return new Response("{}", { status: 201 });
    });

    const req = new Request("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "application/octet-stream",
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-filename": "oversized.pdf",
      },
      body: oversizedStream,
      // @ts-expect-error Node fetch duplex option
      duplex: "half",
    });

    const res = await forwardLibraryUploadStream(req, {
      env: TEST_ENV,
      readFile: () => "service-secret",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    expect(res.status).toBe(413);
    // Upstream never receives bytes past the 300 MB cap (18 * 16 MB = 288 MB),
    // and source stream is cancelled early without reading remaining chunks!
    expect(forwardedToUpstreamBytes).toBe(18 * 16 * 1024 * 1024);
    expect(forwardedToUpstreamBytes).toBeLessThanOrEqual(MAX_UPLOAD_BYTES);
    expect(pulledChunks).toBeLessThanOrEqual(20);
  });

  it("returns 400 when streamed upload has 0 bytes", async () => {
    const emptyStream = makeChunkStream([new Uint8Array(0)]);
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      await drainBodyStream(init?.body);
      return new Response("{}", { status: 201 });
    });

    const req = new Request("https://brain.tailnet.ts.net/api/library/uploads", {
      method: "POST",
      headers: {
        "content-type": "application/octet-stream",
        "tailscale-user-login": "owner@tailnet.ts.net",
        "x-tr-filename": "empty.pdf",
      },
      body: emptyStream,
      // @ts-expect-error Node fetch duplex option
      duplex: "half",
    });

    const res = await forwardLibraryUploadStream(req, {
      env: TEST_ENV,
      readFile: () => "service-secret",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    expect(res.status).toBe(400);
    const json = (await res.json()) as { error: string };
    expect(json.error).toMatch(/empty/i);
  });
});
