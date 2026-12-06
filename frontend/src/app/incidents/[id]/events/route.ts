import { apiUrl } from "@/lib/config";
import { readToken } from "@/lib/session";

// The browser opens this address; only this server talks to the API (D33), so
// the token is added here and never reaches the page. Nothing is changed in
// the stream on its way through.
export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DIGITS = /^\d{1,18}$/;

function plain(status: number): Response {
  return new Response(null, { status, headers: { "Cache-Control": "no-store" } });
}

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  const { id } = await params;
  if (!UUID.test(id)) return plain(404);
  const token = await readToken();
  if (!token) return plain(401);

  // Only numbers are passed on, so nothing else can ride along to the API
  const after = new URL(request.url).searchParams.get("after");
  const target = `${apiUrl()}/incidents/${id}/events${after && DIGITS.test(after) ? `?after=${after}` : ""}`;
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
    Accept: "text/event-stream",
  };
  const lastId = request.headers.get("last-event-id");
  if (lastId && DIGITS.test(lastId)) headers["Last-Event-ID"] = lastId;

  let upstream: Response;
  try {
    // request.signal: when the browser leaves, the connection to the API ends too
    upstream = await fetch(target, { headers, cache: "no-store", signal: request.signal });
  } catch {
    return plain(502);
  }
  if (!upstream.ok || !upstream.body) {
    return plain(upstream.status === 401 || upstream.status === 404 ? upstream.status : 502);
  }
  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
