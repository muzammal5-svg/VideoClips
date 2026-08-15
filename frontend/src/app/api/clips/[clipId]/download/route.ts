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

  const backendUrl = `${BACKEND}/api/clips/${clipId}/download`;

  try {
    const backendRes = await fetch(backendUrl, {
      headers: { Authorization: `Bearer ${token}` },
    });

    if (!backendRes.ok) {
      return NextResponse.json({ detail: "Clip not found" }, { status: backendRes.status });
    }

    // Stream the response body directly — don't buffer the whole file in memory
    const disposition =
      backendRes.headers.get("content-disposition") ||
      `attachment; filename="clip_${clipId}.mp4"`;

    const headers = new Headers({
      "Content-Type": "video/mp4",
      "Content-Disposition": disposition,
      "Cache-Control": "private, no-store",
    });

    const contentLength = backendRes.headers.get("content-length");
    if (contentLength) headers.set("Content-Length", contentLength);

    return new NextResponse(backendRes.body, { status: 200, headers });
  } catch {
    return NextResponse.json({ detail: "Upstream error" }, { status: 502 });
  }
}
