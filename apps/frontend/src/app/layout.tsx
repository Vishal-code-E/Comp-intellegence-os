import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { Providers } from "@/components/providers";
import { THEME_BOOT_SCRIPT } from "@/lib/theme-boot";
import "./globals.css";

// Bundled under the SIL Open Font License (see ./fonts/*-license.txt). No font CDN.
const dmSans = localFont({
  src: [
    { path: "./fonts/DMSans_400Regular.ttf", weight: "400", style: "normal" },
    { path: "./fonts/DMSans_700Bold.ttf", weight: "700", style: "normal" },
  ],
  variable: "--font-dm",
  display: "swap",
  fallback: ["Arial", "sans-serif"],
});
const lora = localFont({
  src: [{ path: "./fonts/Lora_400Regular_Italic.ttf", weight: "400", style: "italic" }],
  variable: "--font-lora",
  display: "swap",
  fallback: ["Georgia", "serif"],
});

const BRAND = "/compeior/brand";

export const metadata: Metadata = {
  title: { default: "compeior — Competitor intelligence for SaaS teams", template: "%s · compeior" },
  description: "Track competitor pricing, product launches and website changes, with the evidence behind every update.",
  applicationName: "compeior",
  icons: {
    icon: [
      { url: `${BRAND}/favicon.svg`, type: "image/svg+xml" },
      { url: `${BRAND}/icon-32.png`, sizes: "32x32", type: "image/png" },
      { url: `${BRAND}/icon-16.png`, sizes: "16x16", type: "image/png" },
      { url: `${BRAND}/icon-192.png`, sizes: "192x192", type: "image/png" },
      { url: `${BRAND}/icon-512.png`, sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: `${BRAND}/icon-180.png`, sizes: "180x180", type: "image/png" }],
  },
};

// Midnight: the favicon tile and dark surfaces.
export const viewport: Viewport = { themeColor: "#08192e" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // data-theme is set before paint by THEME_BOOT_SCRIPT, so React may see a different value.
    <html lang="en" data-theme="light" suppressHydrationWarning className={`${dmSans.variable} ${lora.variable}`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body className="min-h-dvh font-sans antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-card focus:p-2 focus:text-ink">
          Skip to content
        </a>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
