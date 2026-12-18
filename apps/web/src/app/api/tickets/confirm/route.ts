import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  return proxyJson(request, "/v1/tickets/confirm", {
    method: "POST",
    forwardBody: true,
    forwardSession: true,
  });
}
