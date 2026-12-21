/**
 * The public site keeps the light compeior identity in every theme: its hero
 * artwork and gradients are drawn for a white page. The app follows the
 * theme the person picks (Light, Dark or System).
 */
export default function MarketingLayout({ children }: { children: React.ReactNode }) {
  return <div data-theme="light" className="min-h-dvh bg-background text-foreground">{children}</div>;
}
