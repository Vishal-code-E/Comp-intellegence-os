"use client";
import * as React from "react";
import { SIDEBAR_KEY } from "./theme-boot";

/*
 * Desktop sidebar collapse, saved per browser. The state lives on
 * html[data-sidebar] (set before paint by THEME_BOOT_SCRIPT), so CSS lays out
 * the rail with no flash; this hook only reads and flips it.
 */
const listeners = new Set<() => void>();
const read = () => document.documentElement.dataset.sidebar === "collapsed";

export function useSidebarCollapsed(): [boolean, () => void] {
  const subscribe = React.useCallback((cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; }, []);
  const collapsed = React.useSyncExternalStore(subscribe, read, () => false);
  const toggle = React.useCallback(() => {
    const next = !read();
    if (next) document.documentElement.dataset.sidebar = "collapsed";
    else delete document.documentElement.dataset.sidebar;
    try {
      if (next) localStorage.setItem(SIDEBAR_KEY, "collapsed");
      else localStorage.removeItem(SIDEBAR_KEY);
    } catch { /* private mode: this page only */ }
    listeners.forEach((l) => l());
  }, []);
  return [collapsed, toggle];
}
