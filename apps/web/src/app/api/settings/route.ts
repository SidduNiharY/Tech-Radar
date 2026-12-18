import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  return proxyJson(request, "/v1/settings");
}

export async function PUT(request: NextRequest) {
  return proxyJson(request, "/v1/settings", {
    method: "PUT",
    forwardBody: true,
  });
}
