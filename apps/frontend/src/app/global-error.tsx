"use client";
import * as React from "react";
import { reportError } from "@/lib/report-error";

/** Last resort: the root layout itself failed, so no app styles or fonts are available. */
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  React.useEffect(() => reportError(error, "render"), [error]);
  return (
    <html lang="en" style={{ colorScheme: "light dark" }}>
      <body style={{ fontFamily: "Arial, sans-serif", textAlign: "center", padding: "20vh 24px" }}>
        <title>compeior</title>
        <h1>compeior didn&apos;t load</h1>
        <p>Something went wrong on our side. Your data is safe.</p>
        <button type="button" onClick={() => retry()}>Try again</button>
      </body>
    </html>
  );
}
