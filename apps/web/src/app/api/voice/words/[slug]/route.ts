import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { isValidSlug, proxyAudio } from "@/lib/api/server";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ slug: string }> }
) {
  const { slug } = await params;
  if (!isValidSlug(slug)) {
    return NextResponse.json({ error: "Invalid word slug" }, { status: 400 });
  }
  return proxyAudio(request, `/v1/voice/words/${slug}`);
}
