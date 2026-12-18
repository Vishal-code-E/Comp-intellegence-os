import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { Providers } from "@/components/providers";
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

export const metadata: Metadata = {
  title: { default: "Signalmark — Competitor intelligence for SaaS teams", template: "%s · Signalmark" },
  description: "Track competitor pricing, product launches and website changes, with the evidence behind every update.",
};

export const viewport: Viewport = { themeColor: "#09172b" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${dmSans.variable} ${lora.variable}`}>
      <body className="min-h-dvh font-sans antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:p-2 focus:text-ink">
          Skip to content
        </a>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
