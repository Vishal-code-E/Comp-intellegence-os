// Placeholder research view. Full dashboard is deferred until the pipeline is validated.
type Source = {
  id: string;
  canonical_url: string;
  policy_status: string;
  health_status: string;
  last_success_at: string | null;
};

const API = process.env.COMI_API_URL ?? "http://localhost:8000";
// Read on the server only (this is a server component); never sent to the browser.
const ADMIN_TOKEN = process.env.COMI_ADMIN_TOKEN ?? "";

async function loadSources(): Promise<Source[]> {
  try {
    const res = await fetch(`${API}/v1/research/sources`, {
      cache: "no-store",
      headers: { "x-admin-token": ADMIN_TOKEN },
    });
    return res.ok ? res.json() : [];
  } catch {
    return [];
  }
}

export default async function Page() {
  const sources = await loadSources();
  return (
    <main>
      <h1>Research sources</h1>
      <p>Prototype view of the public source registry. Not a tenant dashboard.</p>
      <table cellPadding={6}>
        <thead>
          <tr><th>URL</th><th>Policy</th><th>Health</th><th>Last success</th></tr>
        </thead>
        <tbody>
          {sources.map((s) => (
            <tr key={s.id}>
              <td>{s.canonical_url}</td>
              <td>{s.policy_status}</td>
              <td>{s.health_status}</td>
              <td>{s.last_success_at ?? "never"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
