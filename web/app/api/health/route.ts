export function GET() {
  return Response.json({ service: "web", status: "stub", details: { built_in: "milestone 7" } });
}
