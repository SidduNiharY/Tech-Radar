import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const exam = request.nextUrl.searchParams.get("exam")?.trim();
  if (!exam || exam.length > 40) {
    return NextResponse.json({ error: "Missing or invalid exam parameter" }, { status: 400 });
  }
  const qs = new URLSearchParams({ exam });
  const topic = request.nextUrl.searchParams.get("topic")?.trim();
  if (topic && topic.length <= 120) {
    qs.set("topic", topic);
  }
  return proxyJson(request, `/v1/exams/pyq/next?${qs.toString()}`);
}
