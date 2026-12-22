import { Alert } from "../ui/alert";

/** What monitoring covers today (shown wherever pages are chosen). */
export function CoverageNotice() {
  return (
    <Alert tone="info" title="What we can monitor today" role="status">
      <ul className="mt-1 list-disc space-y-1 pl-5">
        <li><strong>Pricing pages</strong>: plan names, prices, billing periods and trials read from the public page.</li>
        <li><strong>Product pages</strong>: sections added, removed or reworded.</li>
        <li><strong>Release notes and changelogs</strong>: new entries, with their date or version.</li>
        <li>Pages that build their content with JavaScript are opened in an isolated browser, within your plan&apos;s browser time.</li>
        <li>Pages that need a login or that block automated access can&apos;t be monitored. We never bypass robots.txt, CAPTCHAs or blocking.</li>
        <li>A change shows in your feed only after it is seen on two consecutive checks.</li>
      </ul>
    </Alert>
  );
}
