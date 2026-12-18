import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

const WEEK_RE = /^\d{4}-W\d{2}$/;

export async function GET(request: NextRequest) {
  const week = request.nextUrl.searchParams.get("week")?.trim();
  if (week) {
    if (!WEEK_RE.test(week)) {
      return NextResponse.json({ error: "Invalid week format (YYYY-Www)" }, { status: 400 });
    }
    return proxyJson(request, `/v1/progress?week=${encodeURIComponent(week)}`);
  }
  return proxyJson(request, "/v1/progress");
}
