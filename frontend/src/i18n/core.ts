/**
 * Localization core — pure functions shared by server and client code (no React).
 * See ./index.tsx for the provider/hook and the conventions.
 */
import kkData from "./locales/kk.data.json";
import kk from "./locales/kk.json";

export type Lang = "ru" | "kk";
export const LANGS: { code: Lang; short: string; label: string }[] = [
  { code: "kk", short: "KZ", label: "Қазақша" },
  { code: "ru", short: "RU", label: "Русский" },
];
export const DEFAULT_LANG: Lang = "ru";
export const LANG_COOKIE = "lactocore_lang";

type Dict = Record<string, string>;
const DICTS: Record<Lang, Dict | null> = { ru: null, kk: kk as Dict };
/** Reference data stored in the database (group and breed names): display-only translations. */
const DATA_DICTS: Record<Lang, Dict | null> = { ru: null, kk: kkData as Dict };
const INTL_LOCALE: Record<Lang, string> = { ru: "ru-RU", kk: "kk-KZ" };

export type Vars = Record<string, string | number | null | undefined>;

let current: Lang = DEFAULT_LANG;

/** Called by the provider when the language changes. */
export function setCurrentLang(lang: Lang) {
  current = lang;
}
const warned = new Set<string>();

export function isLang(v: unknown): v is Lang {
  return v === "ru" || v === "kk";
}

/** Current UI language outside React (formatters, API client). */
export function currentLang(): Lang {
  return current;
}

/** BCP-47 locale for Intl APIs (dates, numbers). */
export function intlLocale(lang: Lang = current): string {
  return INTL_LOCALE[lang];
}

function interpolate(s: string, vars?: Vars): string {
  if (!vars) return s;
  return s.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k] ?? "") : m));
}

export function translate(lang: Lang, id: string, vars?: Vars): string {
  const dict = DICTS[lang];
  let s = id;
  if (dict) {
    const hit = dict[id];
    if (hit) s = hit;
    else if (process.env.NODE_ENV !== "production" && !warned.has(id)) {
      warned.add(id);
      console.warn(`[i18n] missing ${lang} translation:`, id);
    }
  }
  return interpolate(s, vars);
}

/** Marks a module-level string as a message id (identity at runtime; picked up by `npm run i18n:check`). */
export function msg<T extends string>(id: T): T {
  return id;
}

/**
 * A module-level label map whose values are message ids. Reading a value returns it translated into the
 * current language (the map is read during render, so it follows the language switch).
 */
export function msgMap<T extends Record<string, string>>(map: T): T {
  return new Proxy(map, {
    get(target, key, receiver) {
      const v = Reflect.get(target, key, receiver);
      return typeof v === "string" ? translate(current, v) : v;
    },
  });
}

/** Translate with the current language. For helpers that run during render; components use `useI18n().t`. */
export function t(id: string, vars?: Vars): string {
  return translate(current, id, vars);
}

/**
 * Translate a value that may come from the backend or the database (status label, group name, rule title).
 * Known values are translated; unknown ones (user data, names) are shown as stored — without dev warnings.
 */
export function tData(value: string | null | undefined, lang: Lang = current): string {
  if (value === null || value === undefined) return "";
  return DATA_DICTS[lang]?.[value] || DICTS[lang]?.[value] || value;
}

