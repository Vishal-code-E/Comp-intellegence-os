"use client";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/lib/api/client";
import { Button } from "../ui/button";

const NAMES = { google: "Google", microsoft: "Microsoft" } as const;

/** Only providers configured on the API are offered. The browser navigates
 * to the API's authorization-code flow (PKCE, state, nonce happen there). */
export function SsoButtons() {
  const providers = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: () => unwrap(api.GET("/v1/auth/providers")),
    staleTime: Infinity,
  });
  if (!providers.data?.length) return null;
  return (
    <div className="grid gap-2">
      {providers.data.map((p) => (
        <Button key={p} variant="outline" asChild>
          <a href={`/v1/auth/${p}/login`}>Continue with {NAMES[p]}</a>
        </Button>
      ))}
      <p className="relative my-2 text-center text-xs text-muted-foreground">or with email</p>
    </div>
  );
}
