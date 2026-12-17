import { Alert } from "../ui/alert";

/** What monitoring covers today (shown wherever pages are chosen). */
export function CoverageNotice() {
  return (
    <Alert tone="info" title="What we can monitor today" role="status">
      <ul className="mt-1 list-disc space-y-1 pl-5">
        <li><strong>Pricing pages</strong>: plan names, prices, billing periods and trials from public HTML (JSON-LD or price cards).</li>
        <li><strong>Product and changelog pages</strong> aren&apos;t extracted yet. You can&apos;t add them for now.</li>
        <li>Pages that need a login, that build prices only with JavaScript, or that block automated access can&apos;t be monitored. We never bypass robots.txt, CAPTCHAs or blocking.</li>
        <li>A change shows in your feed only after it is seen on two consecutive checks.</li>
      </ul>
    </Alert>
  );
}
