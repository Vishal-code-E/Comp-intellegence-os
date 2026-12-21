"use client";
import * as React from "react";
import { THEME_KEY } from "./theme-boot";

export type ThemePref = "light" | "dark" | "system";
export type Theme = "light" | "dark";

export { THEME_KEY };

function readPref(): ThemePref {
  try {
    const p = localStorage.getItem(THEME_KEY);
    return p === "light" || p === "dark" ? p : "system";
  } catch {
    return "system";
  }
}

function systemTheme(): Theme {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

const listeners = new Set<() => void>();
function emit() { listeners.forEach((l) => l()); }

function apply(pref: ThemePref) {
  document.documentElement.dataset.theme = pref === "system" ? systemTheme() : pref;
}

/** The saved preference, the theme in effect, and a setter that saves and applies it. */
export function useTheme(): { pref: ThemePref; theme: Theme; setPref: (p: ThemePref) => void } {
  const subscribe = React.useCallback((cb: () => void) => {
    listeners.add(cb);
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const onSystem = () => { if (readPref() === "system") { apply("system"); cb(); } };
    mq?.addEventListener("change", onSystem);
    return () => { listeners.delete(cb); mq?.removeEventListener("change", onSystem); };
  }, []);
  const pref = React.useSyncExternalStore(subscribe, readPref, () => "system" as ThemePref);
  const theme = React.useSyncExternalStore(
    subscribe,
    () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light") as Theme,
    () => "light" as Theme,
  );
  const setPref = React.useCallback((p: ThemePref) => {
    try {
      if (p === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, p);
    } catch { /* private mode: applies for this page only */ }
    apply(p);
    emit();
  }, []);
  return { pref, theme, setPref };
}
