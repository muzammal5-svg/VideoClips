import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { BACKEND } from "@/lib/backend";

/**
 * Streaming ZIP proxy for "Download all".
 *
 * The browser can't attach an Authorization header to a plain <a> navigation,
 * so Next.js fetches the archive with the cookie token and pipes the body back.
 * The body is never buffered in memory — it flows through as a stream, so a
 * project with dozens of clips stays cheap.
 */
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ projectId: string }> }
) {
  const { projectId } = await params;

  const cookieStore = await cookies();
  const token =
    cookieStore.get("vc_token")?.value ||
    request.headers.get("authorization")?.replace("Bearer ", "") ||
    request.nextUrl.searchParams.get("token");

  if (!token) {
    return NextResponse.json({ detail: "Not authenticated" }, { status: 401 });
  }

  try {
    const backendRes = await fetch(`${BACKEND}/api/projects/${projectId}/download`, {
      headers: { Authorization: `Bearer ${token}` },
    });

    if (!backendRes.ok) {
      const body = await backendRes.text();
      let detail = "Project not available";
      try {
        detail = JSON.parse(body).detail ?? detail;
      } catch {
        // non-JSON error body; keep the fallback message
      }
      return NextResponse.json({ detail }, { status: backendRes.status });
    }

    const headers = new Headers({
      "Content-Type": "application/zip",
      "Cache-Control": "no-store",
    });
    const disposition = backendRes.headers.get("content-disposition");
    if (disposition) headers.set("Content-Disposition", disposition);

    return new NextResponse(backendRes.body, {
      status: backendRes.status,
      headers,
    });
  } catch {
    return NextResponse.json({ detail: "Upstream error" }, { status: 502 });
  }
}
