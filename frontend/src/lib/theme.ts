"use client";

import { useEffect, useState } from "react";
import { msgMap } from "@/i18n";

/**
 * Single theme system for the whole app: <html data-theme="light|dark|system">, CSS variables in
 * globals.css, preference in localStorage. The pre-rename key («boviid-theme») is still read so existing
 * users keep their choice. layout.tsx applies it before first paint (no flash of the wrong theme).
 */
export type Theme = "light" | "dark" | "system";
export const THEME_KEY = "lactocore-theme";
export const LEGACY_THEME_KEY = "boviid-theme";
const EVENT = "lactocore-theme";

function read(): Theme {
  try {
    const t = localStorage.getItem(THEME_KEY) ?? localStorage.getItem(LEGACY_THEME_KEY);
    return t === "light" || t === "dark" || t === "system" ? t : "dark";
  } catch {
    return "dark";
  }
}

function syncMeta(t: Theme) {
  const dark = t === "dark" || (t === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#0b0c0e" : "#f5f5f7");
}

export function applyTheme(t: Theme) {
  document.documentElement.setAttribute("data-theme", t);
  try {
    localStorage.setItem(THEME_KEY, t);
  } catch {
    /* storage unavailable (private mode) — the choice still applies to this tab */
  }
  syncMeta(t);
  window.dispatchEvent(new CustomEvent(EVENT, { detail: t }));
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>("dark");
  useEffect(() => {
    setTheme(read());
    syncMeta(read());
    const on = (e: Event) => setTheme((e as CustomEvent<Theme>).detail);
    const storage = (e: StorageEvent) => {
      if (e.key === THEME_KEY || e.key === LEGACY_THEME_KEY) {
        const t = read();
        document.documentElement.setAttribute("data-theme", t);
        setTheme(t);
      }
    };
    window.addEventListener(EVENT, on);
    window.addEventListener("storage", storage);
    return () => {
      window.removeEventListener(EVENT, on);
      window.removeEventListener("storage", storage);
    };
  }, []);
  return { theme, apply: applyTheme };
}

export const THEME_LABELS: Record<Theme, string> = msgMap({ light: "Светлая", dark: "Тёмная", system: "Как в системе" });
