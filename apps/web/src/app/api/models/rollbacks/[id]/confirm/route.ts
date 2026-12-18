import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { isValidDbId, proxyJson } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  if (!isValidDbId(id)) {
    return NextResponse.json({ error: "Invalid rollback id" }, { status: 400 });
  }
  return proxyJson(request, `/v1/models/rollbacks/${id}/confirm`, {
    method: "POST",
    forwardBody: true,
    forwardSession: true,
  });
}
