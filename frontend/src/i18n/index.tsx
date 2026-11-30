"use client";

/**
 * UI localization (Kazakh / Russian).
 *
 * Russian is the source language: every user-facing string in the code is written in Russian and
 * wrapped in `t("…")` (inside components) or `msg("…")` (module-level constants, translated later
 * at render time with `t(value)`). The Russian text itself is the message id — the same approach as
 * gettext/Lingui. `locales/kk.json` maps each id to its Kazakh translation.
 *
 * - Missing translation → the Russian source is shown (never a crash, never an empty label);
 *   in development a warning is logged once per id. `npm run i18n:check` fails on missing or
 *   unused ids, so the dictionary always stays in sync with the code.
 * - Interpolation: `t("Найдено {n} животных", { n })`.
 * - The choice is stored in a cookie (read by the server for the first paint and by the backend)
 *   and in localStorage; switching re-renders the tree without a page reload.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { currentLang, DEFAULT_LANG, intlLocale, isLang, type Lang, LANG_COOKIE, setCurrentLang, t, tData, translate, type Vars } from "./core";

export * from "./core";

const LANG_KEY = "lactocore-lang";

type Ctx = { lang: Lang; setLang: (l: Lang) => void; t: (id: string, vars?: Vars) => string; td: (v: string | null | undefined) => string; locale: string };
const I18nCtx = createContext<Ctx | null>(null);

function persist(lang: Lang) {
  try {
    localStorage.setItem(LANG_KEY, lang);
  } catch {
    /* storage unavailable — the cookie below still keeps the choice */
  }
  document.cookie = `${LANG_COOKIE}=${lang}; path=/; max-age=31536000; samesite=lax`;
}

export function I18nProvider({ initialLang, children }: { initialLang?: Lang; children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initialLang ?? DEFAULT_LANG);
  setCurrentLang(lang);

  useEffect(() => {
    // The cookie is authoritative (the server rendered with it); localStorage restores the choice if cookies were cleared.
    if (!initialLang) {
      try {
        const saved = localStorage.getItem(LANG_KEY);
        if (isLang(saved) && saved !== lang) setLangState(saved);
      } catch {
        /* ignore */
      }
    }
    // Run once on mount only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setCurrentLang(lang);
    document.documentElement.lang = lang;
  }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setCurrentLang(l);
    persist(l);
    setLangState(l);
  }, []);

  const value = useMemo<Ctx>(
    () => ({
      lang,
      setLang,
      t: (id, vars) => translate(lang, id, vars),
      td: (v) => tData(v, lang),
      locale: intlLocale(lang),
    }),
    [lang, setLang],
  );
  return <I18nCtx.Provider value={value}>{children}</I18nCtx.Provider>;
}

/** Subscribe a component to the UI language. */
export function useI18n(): Ctx {
  const c = useContext(I18nCtx);
  if (c) return c;
  // Outside the provider (tests, isolated rendering): Russian, no switching.
  return { lang: currentLang(), setLang: () => {}, t, td: (v) => tData(v), locale: intlLocale() };
}
