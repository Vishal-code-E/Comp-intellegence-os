"use client";
import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import * as React from "react";
import { Button } from "./ui/button";

const NEXT = { light: "dark", dark: "system", system: "light" } as const;
const LABEL = { light: "Light theme", dark: "Dark theme", system: "System theme" } as const;

export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = React.useState(false);
  React.useEffect(() => setMounted(true), []);
  const current = (mounted ? theme : "system") as keyof typeof NEXT;
  const Icon = current === "light" ? Sun : current === "dark" ? Moon : Monitor;
  return (
    <Button variant="ghost" size="icon" onClick={() => setTheme(NEXT[current] ?? "system")}
      aria-label={`${LABEL[current] ?? "Theme"}. Switch to ${LABEL[NEXT[current] ?? "light"].toLowerCase()}`}>
      <Icon aria-hidden />
    </Button>
  );
}
