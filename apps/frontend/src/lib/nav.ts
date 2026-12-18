/** Only same-site relative paths are allowed as post-login destinations. */
export function safeNext(next: string | null | undefined, fallback = "/app"): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return fallback;
  return next;
}

const LAST_ORG = "comi.lastOrg";
export function rememberOrg(orgId: string) {
  try { localStorage.setItem(LAST_ORG, orgId); } catch { /* private mode */ }
}
export function lastOrg(): string | null {
  try { return localStorage.getItem(LAST_ORG); } catch { return null; }
}
