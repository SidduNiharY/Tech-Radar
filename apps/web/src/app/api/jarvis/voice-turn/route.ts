import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  // FastAPI /v1/jarvis/voice-turn waits up to 8s for local STT + turn + TTS before returning slow=true
  return proxyJson(request, "/v1/jarvis/voice-turn", {
    method: "POST",
    forwardBody: true,
    timeoutMs: 25_000,
  });
}
