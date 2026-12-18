import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { isValidDbId, proxyAudio } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  if (!isValidDbId(id)) {
    return NextResponse.json({ error: "Invalid session id" }, { status: 400 });
  }
  return proxyAudio(request, `/v1/voice/sessions/${id}/audio`);
}
