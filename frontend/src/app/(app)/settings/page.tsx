"use client";

import { Check, Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { ProviderSettings } from "@/components/assistant/ProviderSettings";
import { Pill } from "@/components/ui/Badges";
import { Field } from "@/components/ui/Dialog";
import { ErrorState, PageHeader, Skeleton } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDateTime } from "@/lib/format";
import { type Theme, THEME_LABELS, useTheme } from "@/lib/theme";
import { useI18n, msgMap, tData } from "@/i18n";

type S = {
  farm: Record<string, string | number | null>;
  identifiers: { inzh_pattern: string; rules: string[] };
  import: { max_upload_mb: number; sheets: string[]; date_formats: string[]; idempotency: string };
  dictionaries: { groups: { code: string; name: string; category: string; patterns: string[] }[]; breeds: { code: string; name: string; aliases: string[] }[]; statuses: Record<string, string> };
  ai: { mode: string; provider_model: string | null; source: string; query_timeout_ms: number; max_rows: number; note: string };
  roles: { code: string; label: string; permissions: string[] }[];
  can_edit: boolean;
};
type Tab = "profile" | "appearance" | "farm" | "tasks" | "dict" | "ids" | "import" | "ai" | "roles";
const CAT: Record<string, string> = msgMap({ lactating: "Лактация", dry: "Сухостой", hospital: "Госпиталь", young: "Молодняк", heifer: "Тёлки", other: "Прочее" });

export default function SettingsPage() {
  const { t } = useI18n();
  const { user, can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<S>("/api/settings");
  const users = useApi<{ id: number; username: string; full_name: string; position: string; roles: string[]; is_active: boolean; last_login_at: string | null }[]>(can("users:read") ? "/api/settings/users" : null);
  const [tab, setTab] = useState<Tab>("profile");
  const [farm, setFarm] = useState({ farm_name: "", farm_region: "", scc_threshold: "200" });
  useEffect(() => {
    if (data) setFarm({ farm_name: String(data.farm.farm_name || ""), farm_region: String(data.farm.farm_region || ""), scc_threshold: String(data.farm.scc_threshold || 200) });
  }, [data]);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="anim-fade-up">
      <PageHeader title={t("Настройки")} description={t("Профиль, параметры фермы, справочники нормализации, правила идентификации, импорт и подключение ИИ.")} />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "profile", label: t("Профиль") },
          { value: "appearance", label: t("Оформление") },
          { value: "farm", label: t("Ферма") },
          { value: "tasks", label: t("Правила задач") },
          { value: "dict", label: t("Справочники") },
          { value: "ids", label: t("Идентификаторы") },
          { value: "import", label: t("Импорт") },
          { value: "ai", label: t("ИИ-провайдер") },
          { value: "roles", label: t("Роли и доступ") },
        ]}
      />
      <div className="mt-5">
        {!data ? (
          <Skeleton className="h-60" />
        ) : tab === "profile" ? (
          <div className="card card-pad max-w-2xl">
            <dl className="grid grid-cols-2 gap-4 text-[13.5px]">
              <div>
                <dt className="text-[12px] text-ink-3">{t("Имя")}</dt>
                <dd className="font-medium">{user?.full_name}</dd>
              </div>
              <div>
                <dt className="text-[12px] text-ink-3">{t("Логин")}</dt>
                <dd className="font-mono">{user?.username}</dd>
              </div>
              <div>
                <dt className="text-[12px] text-ink-3">{t("Должность")}</dt>
                <dd>{user?.position}</dd>
              </div>
              <div>
                <dt className="text-[12px] text-ink-3">{t("Роль")}</dt>
                <dd>
                  <Pill tone="accent">{user?.role_labels.join(", ")}</Pill>
                </dd>
              </div>
            </dl>
            <div className="mt-5 border-t border-line pt-4">
              <div className="eyebrow mb-2">{t("Ваши права")}</div>
              <div className="flex flex-wrap gap-1.5">
                {user?.permissions.map((p) => (
                  <span key={p} className="rounded-md bg-sunken px-2 py-0.5 font-mono text-[11.5px] text-ink-2">
                    {p}
                  </span>
                ))}
              </div>
            </div>
          </div>
        ) : tab === "appearance" ? (
          <Appearance />
        ) : tab === "tasks" ? (
          <TaskRules canEdit={can("settings:write")} />
        ) : tab === "farm" ? (
          <div className="card card-pad max-w-2xl space-y-4">
            {!data.can_edit && (
              <div className="flex items-center gap-2 rounded-xl bg-sunken p-3 text-[13px] text-ink-2">
                <Lock size={14} />{" "}{t("Изменять настройки фермы может руководитель.")}
              </div>
            )}
            <Field label={t("Название хозяйства")}>
              <input className="input" disabled={!data.can_edit} value={farm.farm_name} onChange={(e) => setFarm({ ...farm, farm_name: e.target.value })} />
            </Field>
            <Field label={t("Регион")}>
              <input className="input" disabled={!data.can_edit} value={farm.farm_region} onChange={(e) => setFarm({ ...farm, farm_region: e.target.value })} />
            </Field>
            <Field label={t("Порог СОМК для оповещений, тыс./мл")}>
              <input className="input w-40" disabled={!data.can_edit} inputMode="numeric" value={farm.scc_threshold} onChange={(e) => setFarm({ ...farm, scc_threshold: e.target.value })} />
            </Field>
            {data.can_edit && (
              <button
                className="btn btn-primary"
                onClick={async () => {
                  try {
                    await api("/api/settings", { method: "PUT", body: { ...farm, scc_threshold: Number(farm.scc_threshold) } });
                    toast({ kind: "success", title: t("Настройки сохранены") });
                    reload();
                  } catch (e) {
                    toast({ kind: "error", title: t("Ошибка"), text: (e as ApiError).message });
                  }
                }}
              >
                {t("Сохранить")}
              </button>
            )}
          </div>
        ) : tab === "dict" ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="card overflow-hidden">
              <div className="px-5 pt-4 pb-2">
                <h3 className="section-title">{t("Технологические группы")}</h3>
                <p className="text-[12.5px] text-ink-3">{t("Исходные варианты названий приводятся к каноническим")}</p>
              </div>
              <table className="table dense">
                <thead>
                  <tr>
                    <th>{t("Код")}</th>
                    <th>{t("Группа")}</th>
                    <th>{t("Категория")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.dictionaries.groups.map((g) => (
                    <tr key={g.code}>
                      <td className="font-mono text-[12px] text-ink-3">{g.code}</td>
                      <td className="font-medium">{tData(g.name)}</td>
                      <td className="text-ink-2">{CAT[g.category] || g.category}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="card overflow-hidden">
              <div className="px-5 pt-4 pb-2">
                <h3 className="section-title">{t("Породы и синонимы")}</h3>
              </div>
              <table className="table dense">
                <thead>
                  <tr>
                    <th>{t("Порода")}</th>
                    <th>{t("Распознаваемые варианты")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.dictionaries.breeds.map((b) => (
                    <tr key={b.code}>
                      <td className="font-medium">{tData(b.name)}</td>
                      <td className="text-[12px] text-ink-2">{b.aliases.join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : tab === "ids" ? (
          <div className="card card-pad max-w-3xl">
            <div className="text-[13px] text-ink-2">
              {t("Шаблон корректного ИНЖ:")}{" "}<code className="rounded bg-sunken px-1.5 py-0.5 font-mono">{data.identifiers.inzh_pattern}</code>{" "}{t("(переменная окружения INZH_PATTERN)")}
            </div>
            <ul className="mt-4 space-y-2 text-[13.5px]">
              {data.identifiers.rules.map((r) => (
                <li key={r} className="flex gap-2.5">
                  <Check size={15} className="mt-0.5 shrink-0 text-accent" />
                  {r}
                </li>
              ))}
            </ul>
          </div>
        ) : tab === "import" ? (
          <div className="card card-pad max-w-3xl space-y-3 text-[13.5px]">
            <div>{t("Максимальный размер файла: {max_upload_mb} МБ", { max_upload_mb: data.import.max_upload_mb })}</div>
            <div>{t("Листы: {v}", { v: data.import.sheets.join(", ") })}</div>
            <div>{t("Форматы дат: {v}", { v: data.import.date_formats.join(", ") })}</div>
            <div>{data.import.idempotency}</div>
          </div>
        ) : tab === "ai" ? (
          <ProviderSettings canEdit={can("settings:write")} summary={data.ai} />
        ) : (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              {data.roles.map((r) => (
                <div key={r.code} className="card card-pad">
                  <h3 className="section-title">{r.label}</h3>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {r.permissions.map((p) => (
                      <span key={p} className="rounded-md bg-sunken px-2 py-0.5 font-mono text-[11px] text-ink-2">
                        {p}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
            {users.data && (
              <div className="card overflow-hidden">
                <div className="px-5 pt-4 pb-2">
                  <h3 className="section-title">{t("Пользователи")}</h3>
                </div>
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("Логин")}</th>
                      <th>{t("Имя")}</th>
                      <th>{t("Должность")}</th>
                      <th>{t("Роль")}</th>
                      <th>{t("Последний вход")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.data.map((u) => (
                      <tr key={u.id}>
                        <td className="font-mono">{u.username}</td>
                        <td>{u.full_name}</td>
                        <td className="text-ink-2">{u.position}</td>
                        <td>{u.roles.map((r) => data.roles.find((x) => x.code === r)?.label).join(", ")}</td>
                        <td className="tnum text-ink-2">{fmtDateTime(u.last_login_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function ThemePreview({ t }: { t: "light" | "dark" }) {
  const c = t === "dark" ? { bg: "#0b0c0e", s: "#161618", l: "rgba(255,255,255,.08)", ink: "#f5f5f7", ink2: "#a1a1a6", acc: "#30d158" } : { bg: "#f5f5f7", s: "#ffffff", l: "rgba(0,0,0,.08)", ink: "#1d1d1f", ink2: "#5e5e63", acc: "#248a3d" };
  return (
    <div className="h-[88px] w-full overflow-hidden rounded-xl" style={{ background: c.bg, border: `1px solid ${c.l}` }} aria-hidden>
      <div className="flex h-full">
        <div className="w-[28%] p-2" style={{ borderRight: `1px solid ${c.l}` }}>
          {[0, 1, 2].map((i) => (
            <div key={i} className="mb-1.5 h-1.5 rounded" style={{ background: i === 0 ? c.acc : c.ink2, opacity: i === 0 ? 1 : 0.35, width: `${80 - i * 15}%` }} />
          ))}
        </div>
        <div className="flex-1 p-2">
          <div className="h-full rounded-lg p-2" style={{ background: c.s, border: `1px solid ${c.l}` }}>
            <div className="h-1.5 w-1/2 rounded" style={{ background: c.ink }} />
            <div className="mt-1.5 h-1.5 w-3/4 rounded" style={{ background: c.ink2, opacity: 0.5 }} />
            <div className="mt-3 h-3 w-10 rounded" style={{ background: c.acc }} />
          </div>
        </div>
      </div>
    </div>
  );
}

function Appearance() {
  const { t } = useI18n();
  const { theme, apply } = useTheme();
  const opts: Theme[] = ["light", "dark", "system"];
  return (
    <div className="card card-pad max-w-3xl">
      <div className="section-title">{t("Тема интерфейса")}</div>
      <p className="mt-1 text-[13px] text-ink-2">{t("Выбор сохраняется в этом браузере и применяется до отрисовки страницы. «Как в системе» следует настройке устройства.")}</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-3" role="radiogroup" aria-label={t("Тема интерфейса")}>
        {opts.map((t) => (
          <button
            key={t}
            role="radio"
            aria-checked={theme === t}
            onClick={() => apply(t)}
            className={cx("rounded-2xl border p-3 text-left transition-colors", theme === t ? "border-accent bg-accent-soft" : "border-line hover:bg-fill")}
          >
            {t === "system" ? (
              <div className="grid grid-cols-2 gap-1.5">
                <ThemePreview t="light" />
                <ThemePreview t="dark" />
              </div>
            ) : (
              <ThemePreview t={t} />
            )}
            <div className="mt-2.5 flex items-center justify-between text-[13.5px] font-medium">
              {THEME_LABELS[t]}
              {theme === t && <Check size={15} className="text-accent" />}
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

type Rules = Record<string, number | boolean | string>;
function TaskRules({ canEdit }: { canEdit: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const { data, reload } = useApi<{ rules: Rules; labels: Record<string, string> }>("/api/tasks/rules");
  const [f, setF] = useState<Rules>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (data) setF(data.rules);
  }, [data]);
  if (!data) return <Skeleton className="h-60" />;
  const keys = Object.keys(data.labels);
  const save = async () => {
    setBusy(true);
    try {
      await api("/api/tasks/rules", { method: "PUT", body: Object.fromEntries(keys.map((k) => [k, Number(f[k])])) });
      toast({ kind: "success", title: t("Правила утверждены") });
      reload();
    } catch (e) {
      toast({ kind: "error", title: t("Не сохранено"), text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card card-pad max-w-2xl space-y-4">
      <div>
        <div className="section-title">{t("Сроки для задач воспроизводства")}</div>
        <p className="mt-1 text-[13px] text-ink-2">
          {t("Это регламент хозяйства, а не универсальные ветеринарные нормы.{v}", { v: " " })}
          {data.rules.confirmed ? <Pill tone="ok">{t("утверждено:")}{" "}{String(data.rules.confirmed_by || t("руководитель"))}</Pill> : <Pill tone="warn">{t("значения по умолчанию — не подтверждены")}</Pill>}
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {keys.map((k) => (
          <Field key={k} label={data.labels[k]}>
            <input className="input tnum" inputMode="numeric" disabled={!canEdit} value={String(f[k] ?? "")} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
          </Field>
        ))}
      </div>
      {canEdit ? (
        <button className="btn btn-primary" disabled={busy} onClick={save}>
          {t("Утвердить правила")}
        </button>
      ) : (
        <div className="flex items-center gap-2 text-[12.5px] text-ink-3">
          <Lock size={13} />{" "}{t("Изменяет руководитель")}
        </div>
      )}
    </div>
  );
}
