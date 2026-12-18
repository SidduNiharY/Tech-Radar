import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  return proxyJson(request, "/v1/planner/checkin");
}

export async function POST(request: NextRequest) {
  return proxyJson(request, "/v1/planner/checkin", {
    method: "POST",
    forwardBody: true,
  });
}
