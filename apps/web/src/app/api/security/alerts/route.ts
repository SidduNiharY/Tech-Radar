import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const daysRaw = request.nextUrl.searchParams.get("days")?.trim() ?? "7";
  const days = Number.parseInt(daysRaw, 10);
  if (!Number.isInteger(days) || days < 1 || days > 30) {
    return NextResponse.json({ error: "days must be between 1 and 30" }, { status: 400 });
  }
  return proxyJson(request, `/v1/security/alerts?days=${days}`);
}
