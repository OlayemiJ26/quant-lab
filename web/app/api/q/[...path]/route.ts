// Passes the browser's GET requests to the API, which stays on the private network.
// Only /v1/... is reachable; query strings are passed on unchanged.

export const dynamic = "force-dynamic";

const API_URL = () => process.env.API_URL ?? "http://localhost:8000";

export async function GET(req: Request, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  if (path[0] !== "v1" || path.some((p) => p === ".." || p.includes("/"))) {
    return Response.json({ detail: "not found" }, { status: 404 });
  }
  const url = `${API_URL()}/${path.map(encodeURIComponent).join("/")}${new URL(req.url).search}`;
  try {
    const resp = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(15_000) });
    return new Response(resp.body, {
      status: resp.status,
      headers: { "content-type": resp.headers.get("content-type") ?? "application/json",
                 "cache-control": "no-store" },
    });
  } catch (err) {
    return Response.json({ detail: `API unreachable: ${(err as Error).message}` }, { status: 502 });
  }
}
