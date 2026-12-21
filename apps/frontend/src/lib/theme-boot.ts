/* Shared by the server layout and the client theme hook: no "use client". */

export const THEME_KEY = "compeior.theme";
export const SIDEBAR_KEY = "compeior.sidebar";

/**
 * Runs in <head> before the first paint (see app/layout.tsx), so the saved
 * theme and a collapsed sidebar apply without a flash. Kept tiny and
 * dependency-free.
 */
export const THEME_BOOT_SCRIPT = `(function(){try{var p=localStorage.getItem("${THEME_KEY}");` +
  `var d=p==="dark"||((!p||p==="system")&&matchMedia("(prefers-color-scheme: dark)").matches);` +
  `var h=document.documentElement;h.dataset.theme=d?"dark":"light";` +
  `if(localStorage.getItem("${SIDEBAR_KEY}")==="collapsed")h.dataset.sidebar="collapsed"}catch(e){}})()`;
