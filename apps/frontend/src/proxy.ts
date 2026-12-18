import { type NextRequest, NextResponse } from "next/server";

// Routes that need a session. The cookie is HttpOnly and opaque here: its
// presence only decides whether to show the app or the sign-in page; every
// API call is still authorized by the API (expired sessions return 401 and
// the client sends the user back to /login).
const SESSION_COOKIE = "comi_session";

export function proxy(request: NextRequest) {
  if (request.cookies.has(SESSION_COOKIE)) return NextResponse.next();
  const login = new URL("/login", request.url);
  login.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
  return NextResponse.redirect(login);
}

export const config = {
  matcher: ["/app", "/onboarding/:path*", "/orgs/:path*", "/admin/:path*"],
};
