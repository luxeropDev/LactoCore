"use client";

import { invalidate } from "@/hooks/useApi";
import { LANGS, useI18n } from "@/i18n";
import { cx } from "@/lib/format";

/**
 * KZ | RU switch. Changes the language in place (no reload): the UI re-renders from the dictionaries,
 * and cached API responses are dropped so server-provided texts (errors, labels, assistant answers)
 * are requested again in the new language.
 */
export function LanguageSwitcher({ className }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  return (
    <div className={cx("seg", className)} role="group" aria-label={t("Язык интерфейса")}>
      {LANGS.map((l) => (
        <button
          key={l.code}
          type="button"
          lang={l.code}
          aria-pressed={lang === l.code}
          title={l.label}
          onClick={() => {
            if (l.code === lang) return;
            invalidate("");
            setLang(l.code);
          }}
          className="min-w-[34px] text-[12px] font-semibold tracking-wide"
        >
          {l.short}
        </button>
      ))}
    </div>
  );
}
