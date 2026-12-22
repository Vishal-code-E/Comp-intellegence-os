import type { NextConfig } from "next";

// The browser only ever talks to this origin. /v1/* is proxied to the API so
// its HttpOnly session cookie is first-party and no CORS is needed. The API
// URL is server-side configuration, never shipped to the client.
const API = process.env.COMI_API_URL ?? "http://localhost:8001";

const nextConfig: NextConfig = {
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/v1/:path*", destination: `${API}/v1/:path*` }];
  },
  async redirects() {
    // Stripe used to return to the usage page; billing now has its own.
    return [{
      source: "/orgs/:orgId/usage", has: [{ type: "query", key: "billing" }],
      destination: "/orgs/:orgId/billing", permanent: false,
    }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "X-Frame-Options", value: "DENY" },
          // No framing (clickjacking on payment buttons), no plugins, no <base>
          // or form target that could redirect a page elsewhere.
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'" },
          { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
