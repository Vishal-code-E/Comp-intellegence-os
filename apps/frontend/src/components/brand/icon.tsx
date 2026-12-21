import { cn } from "@/lib/utils";

/** Stroke icons drawn for the marketing site and dialogs (24×24 grid). App navigation uses CompeiorIcon. */
const PATHS = {
  down: "m6 9 6 6 6-6",
  menu: "M3 6h18M3 12h18M3 18h18",
  play: "M6 3v18l15-9Z",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  tag: "M3 3h9l9 9-9 9-9-9Z M8 8h.01",
  cube: "M12 2 2 7.5v10L12 23l10-5.5v-10ZM2 7.5l10 5.6 10-5.6M12 13v10M7 5l10 5",
  doc: "M5 2h10l5 5v15H5ZM14 2v6h6M9 12h7M9 16h7",
  save: "M5 3h14v18l-7-5-7 5Z",
  eye: "M2 12Q12-4 22 12 12 28 2 12ZM15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  calendar: "M3 5h18v16H3zM3 10h18M7 3v4m10-4v4",
  plus: "M5 12h14M12 5v14",
  close: "M6 6l12 12M18 6 6 18",
  bell: "M5 10a7 7 0 0 1 14 0q0 6 3 8H2q3-2 3-8M10 21h4",
  people: "M15 21v-2a6 5 0 0 0-12 0v2M13 7a4 4 0 1 0-8 0 4 4 0 0 0 8 0M16 4q6 3 0 7m2 4q4 0 4 6",
  chart: "M4 21v-7m7 7V3m7 18V9",
  globe: "M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0M2 12h20M12 2Q3 12 12 22 21 12 12 2Z",
  layers: "m2 7 10-5 10 5-10 5Zm0 5 10 5 10-5M2 17l10 5 10-5",
  print: "M6 9V3h12v6M6 17H2V9h20v8h-4M6 14h12v8H6Z",
  expand: "M4 10V4h6m4 0h6v6M4 14v6h6m4 0h6v-6",
  check: "m4 12 5 5 11-11",
} as const;

export type IconName = keyof typeof PATHS;
export const ICON_NAMES = Object.keys(PATHS) as IconName[];

const FILLED: ReadonlySet<IconName> = new Set(["play"]);

export function Icon({ name, className }: { name: IconName; className?: string }) {
  const filled = FILLED.has(name);
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cn("block size-[18px] shrink-0", className)}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

const BRAND = "/compeior/brand";

/**
 * The compeior wordmark from the design system (public/compeior/brand).
 * tone "auto" follows the app theme; "dark" is for midnight surfaces (the
 * marketing hero and footer, the sign-in artwork); "light" pins the light art.
 * The image's alt text is the lowercase product name.
 */
export function Brand({ tone = "auto", className }: { tone?: "auto" | "light" | "dark"; className?: string }) {
  const img = (variant: "light" | "dark", extra?: string) => (
    // Plain <img>: a fixed-size SVG needs no image optimisation.
    <img src={`${BRAND}/compeior-wordmark-${variant}.svg`} alt="compeior" width={549} height={100}
      className={cn("block h-full w-auto", extra)} />
  );
  return (
    <span className={cn("inline-flex h-[30px] shrink-0 items-center", className)}>
      {tone === "auto" ? <>{img("light", "dark:hidden")}{img("dark", "hidden dark:block")}</> : img(tone)}
    </span>
  );
}
