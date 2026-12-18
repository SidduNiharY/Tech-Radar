import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import {
  ApiConfigError,
  MAX_UPLOAD_BYTES,
  sanitizeUploadFilename,
  upstreamFetch,
} from "@/lib/api/server";

export const dynamic = "force-dynamic";

/**
 * Accepts browser multipart/form-data (or raw bytes + X-TR-Filename),
 * sanitizes the filename against path traversal, enforces 300 MB max size,
 * and forwards raw bytes + X-TR-Filename to FastAPI `POST /v1/library/uploads`.
 */
export async function POST(request: NextRequest) {
  const contentType = request.headers.get("content-type") ?? "";
  let fileBytes: ArrayBuffer;
  let rawFilename: string;

  try {
    if (contentType.includes("multipart/form-data")) {
      const formData = await request.formData();
      const entry = formData.get("file");
      if (!(entry instanceof File)) {
        return NextResponse.json(
          { error: "Missing 'file' field in multipart upload" },
          { status: 400 }
        );
      }
      if (entry.size === 0) {
        return NextResponse.json({ error: "File is empty" }, { status: 400 });
      }
      if (entry.size > MAX_UPLOAD_BYTES) {
        return NextResponse.json(
          { error: "File exceeds 300 MB upload limit" },
          { status: 413 }
        );
      }
      rawFilename = entry.name || "upload.bin";
      fileBytes = await entry.arrayBuffer();
    } else {
      const headerName = request.headers.get("x-tr-filename") ?? "";
      if (!headerName.trim()) {
        return NextResponse.json(
          { error: "Missing X-TR-Filename header" },
          { status: 400 }
        );
      }
      rawFilename = decodeURIComponent(headerName);
      fileBytes = await request.arrayBuffer();
      if (fileBytes.byteLength === 0) {
        return NextResponse.json({ error: "File is empty" }, { status: 400 });
      }
      if (fileBytes.byteLength > MAX_UPLOAD_BYTES) {
        return NextResponse.json(
          { error: "File exceeds 300 MB upload limit" },
          { status: 413 }
        );
      }
    }
  } catch {
    return NextResponse.json({ error: "Failed to read upload body" }, { status: 400 });
  }

  const safeHeaderFilename = sanitizeUploadFilename(rawFilename);

  try {
    const upstream = await upstreamFetch("/v1/library/uploads", {
      method: "POST",
      body: fileBytes,
      contentType: "application/octet-stream",
      extraHeaders: {
        "X-TR-Filename": safeHeaderFilename,
      },
      timeoutMs: 120_000,
      request,
    });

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
    if (err instanceof ApiConfigError) {
      return NextResponse.json({ error: err.message }, { status: 503 });
    }
    return NextResponse.json(
      { error: "Backend API is unreachable" },
      { status: 503 }
    );
  }
}
