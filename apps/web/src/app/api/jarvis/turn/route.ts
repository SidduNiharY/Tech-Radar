import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  // FastAPI /v1/jarvis/turn waits up to 8s before returning slow=true
  return proxyJson(request, "/v1/jarvis/turn", {
    method: "POST",
    forwardBody: true,
    timeoutMs: 15_000,
  });
}
