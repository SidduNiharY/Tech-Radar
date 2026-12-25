import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

const ALLOWED_MODES = new Set([
  "conversation",
  "interview_tech",
  "interview_hr",
  "interview_bank",
  "gd",
  "debate",
  "roleplay",
  "explain",
  "read_aloud",
  "shadowing",
]);

export async function GET(request: NextRequest) {
  const mode = (request.nextUrl.searchParams.get("mode") ?? "conversation").trim();
  if (!ALLOWED_MODES.has(mode)) {
    return NextResponse.json(
      { error: "Invalid voice live mode" },
      { status: 400 }
    );
  }
  return proxyJson(
    request,
    `/v1/voice/live/brief?mode=${encodeURIComponent(mode)}`
  );
}
