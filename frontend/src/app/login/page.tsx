"use client";

import { ArrowRight, Loader2, ShieldCheck } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BrandMark } from "@/components/shell/Brand";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx } from "@/lib/format";

const DEMO = [
  { username: "zootech", role: "Зоотехник", text: "Реестр, воспроизводство, перемещения, импорт" },
  { username: "vet", role: "Ветврач", text: "Ветжурнал, лечение, ограничения на молоко" },
  { username: "operator", role: "Оператор", text: "Отёлы, контрольные дойки, переводы" },
  { username: "manager", role: "Руководитель", text: "Аналитика, отчёты, аудит, настройки" },
];
const DEMO_PASSWORD = "BoviID2026!";

function LoginForm() {
  const { login, user, loading } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") || "/dashboard";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [demoUsers, setDemoUsers] = useState(false);
  useEffect(() => {
    fetch("/api/auth/config")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setDemoUsers(!!d?.demo_users))
      .catch(() => setDemoUsers(false));
  }, []);

  useEffect(() => {
    if (!loading && user) router.replace(next.startsWith("/") ? next : "/dashboard");
  }, [loading, user, router, next]);

  const submit = async (u = username, p = password) => {
    setBusy(true);
    setError(null);
    try {
      await login(u.trim(), p);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_minmax(480px,560px)]">
      <section className="relative hidden overflow-hidden border-r border-line-soft bg-surface p-12 lg:flex lg:flex-col">
        <div className="relative flex items-center gap-3">
          <BrandMark size={34} />
          <span className="text-[17px] font-semibold tracking-tight">LactoCore</span>
        </div>
        <div className="relative mt-auto max-w-[560px]">
          <h1 className="text-[44px] leading-[1.05] font-semibold tracking-[-0.035em]">
            Вся история каждого животного —<span className="text-ink-3"> в одном паспорте.</span>
          </h1>
          <p className="mt-5 max-w-[460px] text-[15px] leading-relaxed text-ink-2">
            Реестр, воспроизводство, отёлы, продуктивность и ветеринария, собранные из разрозненных таблиц в единую проверяемую хронологию.
          </p>
          <div className="mt-10 grid grid-cols-3 gap-6 border-t border-line pt-6 text-[13px] text-ink-3">
            <div>
              <div className="text-[15px] font-semibold text-ink">9 журналов</div>
              объединены по ИНЖ и жизненному циклу
            </div>
            <div>
              <div className="text-[15px] font-semibold text-ink">Контроль данных</div>
              дубли, противоречия, пропуски
            </div>
            <div>
              <div className="text-[15px] font-semibold text-ink">Роли и аудит</div>
              права проверяются на сервере
            </div>
          </div>
        </div>
      </section>
      <section className="flex items-center justify-center px-6 py-12">
        <div className="anim-fade-up w-full max-w-[400px]">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <BrandMark size={32} />
            <span className="text-[17px] font-semibold">LactoCore</span>
          </div>
          <h2 className="page-title">Вход в систему</h2>
          <p className="mt-1.5 text-[14px] text-ink-2">Молочная ферма · Северо-Казахстанская область</p>
          <form
            className="mt-8 space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <label className="block">
              <span className="label">Логин</span>
              <input className="input h-11" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
            </label>
            <label className="block">
              <span className="label">Пароль</span>
              <input className="input h-11" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>
            {error && <div className="rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{error}</div>}
            <button className="btn btn-primary h-11 w-full text-[14px]" disabled={busy}>
              {busy ? <Loader2 size={16} className="animate-spin" /> : <>Войти <ArrowRight size={16} /></>}
            </button>
          </form>
          {demoUsers && (
          <div className="mt-9">
            <div className="eyebrow mb-2.5">Демо-доступ · пароль {DEMO_PASSWORD}</div>
            <div className="grid grid-cols-2 gap-2">
              {DEMO.map((d) => (
                <button
                  key={d.username}
                  disabled={busy}
                  onClick={() => {
                    setUsername(d.username);
                    setPassword(DEMO_PASSWORD);
                    submit(d.username, DEMO_PASSWORD);
                  }}
                  className={cx("rounded-[var(--r-lg)] bg-fill p-3 text-left transition-colors hover:bg-fill-strong")}
                >
                  <div className="text-[13px] font-semibold">{d.role}</div>
                  <div className="mt-0.5 text-[11.5px] leading-snug text-ink-3">{d.text}</div>
                </button>
              ))}
            </div>
          </div>
          )}
          <p className="mt-6 flex items-start gap-2 text-[12px] text-ink-3">
            <ShieldCheck size={14} className="mt-0.5 shrink-0" />
            Сессия хранится в защищённой httpOnly-cookie; токен доступа — только в памяти вкладки.
          </p>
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
