// Server-only helper: calls the Comi API with the admin token, which never reaches the browser.
const API = process.env.COMI_API_URL ?? "http://localhost:8000";
const TOKEN = process.env.COMI_ADMIN_TOKEN ?? "";

export async function callComi(path: string, body: unknown): Promise<Response> {
  try {
    const res = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", "x-admin-token": TOKEN },
      body: JSON.stringify(body),
      cache: "no-store",
    });
    return new Response(await res.text(), {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return Response.json({ message: "The analysis service is not reachable." }, { status: 502 });
  }
}
