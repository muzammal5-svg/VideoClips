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

  const backendUrl = `${BACKEND}/api/clips/${clipId}/thumbnail`;

  try {
    const backendRes = await fetch(backendUrl, {
      headers: { Authorization: `Bearer ${token}` },
    });

    if (!backendRes.ok) {
      // Return a 1x1 transparent placeholder instead of an error
      const transparentGif = Buffer.from(
        "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7",
        "base64"
      );
      return new NextResponse(transparentGif, {
        headers: { "Content-Type": "image/gif", "Cache-Control": "public, max-age=60" },
      });
    }

    const body = await backendRes.arrayBuffer();
    return new NextResponse(body, {
      headers: {
        "Content-Type": backendRes.headers.get("content-type") || "image/jpeg",
        "Cache-Control": "public, max-age=86400",
      },
    });
  } catch {
    return NextResponse.json({ detail: "Upstream error" }, { status: 502 });
  }
}
