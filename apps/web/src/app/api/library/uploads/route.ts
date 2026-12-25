import type { NextRequest } from "next/server";
import { forwardLibraryUploadStream } from "@/lib/api/upload-stream";

export const dynamic = "force-dynamic";

/**
 * Streams raw upload bytes + sanitized `X-TR-Filename` directly to FastAPI
 * `POST /v1/library/uploads` (`duplex: "half"`, streaming 300 MB byte-counter,
 * strict `415` multipart refusal per SEC-57 & D48).
 */
export async function POST(request: NextRequest) {
  return forwardLibraryUploadStream(request);
}
