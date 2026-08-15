import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";

import { BACKEND } from "@/lib/backend";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ clipId: string }> }
) {
  const { clipId } = await params;

  const cookieStore = await cookies();
  const token =
    cookieStore.get("vc_token")?.value ||
    request.headers.get("authorization")?.replace("Bearer ", "") ||
    request.nextUrl.searchParams.get("token");

  if (!token) {
    return NextResponse.json({ detail: "Not authenticated" }, { status: 401 });
  }

  const backendUrl = `${BACKEND}/api/clips/${clipId}/stream`;

  // Forward Range header for video seeking support
  const rangeHeader = request.headers.get("range");
  const forwardHeaders: Record<string, string> = {
    Authorization: `Bearer ${token}`,
  };
  if (rangeHeader) forwardHeaders["Range"] = rangeHeader;

  try {
    const backendRes = await fetch(backendUrl, { headers: forwardHeaders });

    if (!backendRes.ok) {
      return NextResponse.json({ detail: "Clip not available" }, { status: backendRes.status });
    }

    const headers = new Headers({
      "Content-Type": "video/mp4",
      "Accept-Ranges": "bytes",
      "Cache-Control": "private, max-age=3600",
    });

    // Forward content length and range headers for proper seeking
    const contentLength = backendRes.headers.get("content-length");
    if (contentLength) headers.set("Content-Length", contentLength);
    const contentRange = backendRes.headers.get("content-range");
    if (contentRange) headers.set("Content-Range", contentRange);

    // Stream the body — don't buffer the whole video
    return new NextResponse(backendRes.body, {
      status: backendRes.status,
      headers,
    });
  } catch {
    return NextResponse.json({ detail: "Upstream error" }, { status: 502 });
  }
}
