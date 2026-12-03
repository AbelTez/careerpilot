import { createClient } from "@/lib/supabase/server";

/**
 * Same-origin proxy for a document PDF.
 *
 * The browser cannot send the Supabase bearer token on a plain link, so this
 * route attaches it server-side and streams the PDF back. It keeps the
 * document behind auth instead of needing a public URL.
 */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string; docId: string }> }
) {
  const { id, docId } = await params;
  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return new Response("Unauthorized", { status: 401 });

  const {
    data: { session },
  } = await supabase.auth.getSession();
  if (!session?.access_token) return new Response("Unauthorized", { status: 401 });

  const base = (
    process.env.API_BASE_URL ||
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    "http://localhost:8000"
  ).replace(/\/$/, "");

  const upstream = await fetch(
    `${base}/api/v1/applications/${id}/documents/${docId}/pdf`,
    {
      headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store",
    }
  );

  if (!upstream.ok) {
    return new Response(await upstream.text(), { status: upstream.status });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition":
        upstream.headers.get("Content-Disposition") ?? "inline",
      "Cache-Control": "no-store",
    },
  });
}
