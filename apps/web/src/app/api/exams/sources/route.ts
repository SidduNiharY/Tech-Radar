import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

const VALID_STATUSES = new Set(["suggested", "confirmed", "dismissed"]);

export async function GET(request: NextRequest) {
  const exam = request.nextUrl.searchParams.get("exam")?.trim();
  if (!exam || exam.length > 40) {
    return NextResponse.json({ error: "Missing or invalid exam parameter" }, { status: 400 });
  }
  const status = request.nextUrl.searchParams.get("status")?.trim() || "suggested";
  if (!VALID_STATUSES.has(status)) {
    return NextResponse.json({ error: "Invalid status parameter" }, { status: 400 });
  }
  return proxyJson(
    request,
    `/v1/exams/sources?exam=${encodeURIComponent(exam)}&status=${encodeURIComponent(status)}`
  );
}
