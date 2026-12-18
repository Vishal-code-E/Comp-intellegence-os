"use client";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/lib/api/client";
import { Button } from "../ui/button";

const NAMES = { google: "Google", microsoft: "Microsoft" } as const;

function Logo({ provider }: { provider: keyof typeof NAMES }) {
  if (provider === "microsoft") {
    return (
      <svg aria-hidden viewBox="0 0 20 20" className="size-[18px]">
        <path fill="#f25022" d="M1 1h8.5v8.5H1z" /><path fill="#7fba00" d="M10.5 1H19v8.5h-8.5z" />
        <path fill="#00a4ef" d="M1 10.5h8.5V19H1z" /><path fill="#ffb900" d="M10.5 10.5H19V19h-8.5z" />
      </svg>
    );
  }
  return (
    <svg aria-hidden viewBox="0 0 24 24" className="size-[18px]">
      <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.6v3h3.9c2.2-2.1 3.5-5.1 3.5-8.8z" />
      <path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.1 0-5.8-2.1-6.7-5H1.3v3.1A12 12 0 0 0 12 24z" />
      <path fill="#FBBC05" d="M5.3 14.3a7.2 7.2 0 0 1 0-4.6V6.6h-4a12 12 0 0 0 0 10.8z" />
      <path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.3 6.6l4 3.1c.9-2.8 3.6-4.9 6.7-4.9z" />
    </svg>
  );
}

/** Only providers configured on the API are offered. The browser navigates
 * to the API's authorization-code flow (PKCE, state, nonce happen there). */
export function SsoButtons({ label = "or continue with email" }: { label?: string }) {
  const providers = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: () => unwrap(api.GET("/v1/auth/providers")),
    staleTime: Infinity,
  });
  if (!providers.data?.length) return null;
  return (
    <div className="grid gap-5">
      <div className="grid gap-3 phone:grid-cols-2">
        {providers.data.map((p) => (
          <Button key={p} variant="outline" size="lg" asChild>
            <a href={`/v1/auth/${p}/login`}><Logo provider={p} /> {NAMES[p]}<span className="sr-only"> sign-in</span></a>
          </Button>
        ))}
      </div>
      <p className="flex items-center gap-4 text-[0.84rem] text-steel before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line">{label}</p>
    </div>
  );
}
