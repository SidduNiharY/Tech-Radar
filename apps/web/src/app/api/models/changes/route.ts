import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  return proxyJson(request, "/v1/models/changes");
}

export async function POST(request: NextRequest) {
  return proxyJson(request, "/v1/models/changes", {
    method: "POST",
    forwardBody: true,
    forwardSession: true,
  });
}
