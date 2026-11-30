"use client";

import { ArrowRight, FlaskConical, Loader2, ShieldCheck } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BrandMark } from "@/components/shell/Brand";
import { LanguageSwitcher } from "@/components/shell/LanguageSwitcher";
import { msg, useI18n } from "@/i18n";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx } from "@/lib/format";

/** Seeded demo accounts (backend app/seed.py). Shown only when the server reports them enabled. */
const DEMO = [
  { role: "zootech", username: "zootech", label: msg("Зоотехник"), text: msg("Реестр, воспроизводство, перемещения, импорт") },
  { role: "vet", username: "vet", label: msg("Ветврач"), text: msg("Ветжурнал, лечение, ограничения на молоко") },
  { role: "operator", username: "operator", label: msg("Оператор"), text: msg("Отёлы, контрольные дойки, переводы") },
  { role: "manager", username: "manager", label: msg("Руководитель"), text: msg("Аналитика, отчёты, аудит, настройки") },
];
/** Published password of the demo accounts (demo environments only — the server disables them in production). */
const DEMO_PASSWORD = "LactoCore2026!";

type AuthConfig = { demo_users: boolean; demo_mode: boolean; demo_roles: string[] };

function LoginForm() {
  const { t } = useI18n();
  const { login, demoLogin, user, loading } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") || "/dashboard";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cfg, setCfg] = useState<AuthConfig>({ demo_users: false, demo_mode: false, demo_roles: [] });
  useEffect(() => {
    fetch("/api/auth/config")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setCfg({ demo_users: !!d.demo_users, demo_mode: !!d.demo_mode, demo_roles: d.demo_roles || [] }))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!loading && user) router.replace(next.startsWith("/") ? next : "/dashboard");
  }, [loading, user, router, next]);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("Сервер недоступен"));
    } finally {
      setBusy(false);
    }
  };
  const submit = (u = username, p = password) => run(() => login(u.trim(), p));

  // Demo mode (server: DEMO_MODE=true): pick a role, the backend signs in as that role's seeded demo account.
  // Otherwise, when demo accounts exist, the same cards fill in the published demo password.
  const demoCards = cfg.demo_mode ? DEMO.filter((d) => cfg.demo_roles.includes(d.role)) : cfg.demo_users ? DEMO : [];

  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_minmax(480px,560px)]">
      <section className="relative hidden overflow-hidden border-r border-line-soft bg-surface p-12 lg:flex lg:flex-col">
        <div className="relative flex items-center gap-3">
          <BrandMark size={34} />
          <span className="text-[17px] font-semibold tracking-tight">LactoCore</span>
        </div>
        <div className="relative mt-auto max-w-[560px]">
          <h1 className="text-[44px] leading-[1.05] font-semibold tracking-[-0.035em]">
            {t("Вся история каждого животного —")}
            <span className="text-ink-3"> {t("в одном паспорте.")}</span>
          </h1>
          <p className="mt-5 max-w-[460px] text-[15px] leading-relaxed text-ink-2">
            {t("Реестр, воспроизводство, отёлы, продуктивность и ветеринария, собранные из разрозненных таблиц в единую проверяемую хронологию.")}
          </p>
          <div className="mt-10 grid grid-cols-3 gap-6 border-t border-line pt-6 text-[13px] text-ink-3">
            <div>
              <div className="text-[15px] font-semibold text-ink">{t("9 журналов")}</div>
              {t("объединены по ИНЖ и жизненному циклу")}
            </div>
            <div>
              <div className="text-[15px] font-semibold text-ink">{t("Контроль данных")}</div>
              {t("дубли, противоречия, пропуски")}
            </div>
            <div>
              <div className="text-[15px] font-semibold text-ink">{t("Роли и аудит")}</div>
              {t("права проверяются на сервере")}
            </div>
          </div>
        </div>
      </section>
      <section className="flex flex-col px-6 py-6">
        <div className="flex justify-end">
          <LanguageSwitcher />
        </div>
        <div className="flex flex-1 items-center justify-center py-6">
          <div className="anim-fade-up w-full max-w-[400px]">
            <div className="mb-8 flex items-center gap-3 lg:hidden">
              <BrandMark size={32} />
              <span className="text-[17px] font-semibold">LactoCore</span>
            </div>
            <h2 className="page-title">{t("Вход в систему")}</h2>
            <p className="mt-1.5 text-[14px] text-ink-2">{t("Молочная ферма · Северо-Казахстанская область")}</p>

            {cfg.demo_mode && (
              <div className="mt-6 rounded-[var(--r-lg)] border border-warn/25 bg-warn-soft p-3.5 text-[12.5px] text-warn" role="note">
                <div className="flex items-center gap-1.5 font-semibold">
                  <FlaskConical size={14} /> {t("Демо-режим для презентации")}
                </div>
                <p className="mt-1 leading-snug">
                  {t("Выберите роль — вход выполняется под заранее созданной демо-учётной записью без пароля. Права роли проверяются сервером как обычно. Не для рабочего использования.")}
                </p>
              </div>
            )}

            {demoCards.length > 0 && (
              <div className="mt-6">
                <div className="eyebrow mb-2.5">
                  {cfg.demo_mode ? t("Войти как") : t("Демо-доступ · пароль {DEMO_PASSWORD}", { DEMO_PASSWORD })}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  {demoCards.map((d) => (
                    <button
                      key={d.role}
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        if (cfg.demo_mode) return run(() => demoLogin(d.role));
                        setUsername(d.username);
                        setPassword(DEMO_PASSWORD);
                        return submit(d.username, DEMO_PASSWORD);
                      }}
                      className={cx("rounded-[var(--r-lg)] bg-fill p-3 text-left transition-colors hover:bg-fill-strong disabled:opacity-60")}
                    >
                      <div className="text-[13px] font-semibold">{t(d.label)}</div>
                      <div className="mt-0.5 text-[11.5px] leading-snug text-ink-3">{t(d.text)}</div>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <form
              className={cx("space-y-4", demoCards.length ? "mt-8 border-t border-line-soft pt-6" : "mt-8")}
              onSubmit={(e) => {
                e.preventDefault();
                submit();
              }}
            >
              {cfg.demo_mode && <div className="eyebrow">{t("Вход по логину и паролю")}</div>}
              <label className="block">
                <span className="label">{t("Логин")}</span>
                <input className="input h-11" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
              </label>
              <label className="block">
                <span className="label">{t("Пароль")}</span>
                <input className="input h-11" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
              </label>
              {error && (
                <div className="rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit" role="alert">
                  {error}
                </div>
              )}
              <button className="btn btn-primary h-11 w-full text-[14px]" disabled={busy}>
                {busy ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : (
                  <>
                    {t("Войти")} <ArrowRight size={16} />
                  </>
                )}
              </button>
            </form>
            <p className="mt-6 flex items-start gap-2 text-[12px] text-ink-3">
              <ShieldCheck size={14} className="mt-0.5 shrink-0" />
              {t("Сессия хранится в защищённой httpOnly-cookie; токен доступа — только в памяти вкладки.")}
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
