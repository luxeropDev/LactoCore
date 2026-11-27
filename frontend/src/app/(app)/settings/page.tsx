"use client";

import { Check, Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { Field } from "@/components/ui/Dialog";
import { ErrorState, PageHeader, Skeleton } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";

type S = {
  farm: Record<string, string | number | null>;
  identifiers: { inzh_pattern: string; rules: string[] };
  import: { max_upload_mb: number; sheets: string[]; date_formats: string[]; idempotency: string };
  dictionaries: { groups: { code: string; name: string; category: string; patterns: string[] }[]; breeds: { code: string; name: string; aliases: string[] }[]; statuses: Record<string, string> };
  ai: { provider: string; model: string | null; enabled: boolean; key_configured: boolean; query_timeout_ms: number; max_rows: number; note: string };
  roles: { code: string; label: string; permissions: string[] }[];
  can_edit: boolean;
};
type Tab = "profile" | "farm" | "dict" | "ids" | "import" | "ai" | "roles";
const CAT: Record<string, string> = { lactating: "Лактация", dry: "Сухостой", hospital: "Госпиталь", young: "Молодняк", heifer: "Тёлки", other: "Прочее" };

export default function SettingsPage() {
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
      <PageHeader title="Настройки" description="Профиль, параметры фермы, справочники нормализации, правила идентификации, импорт и подключение ИИ." />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "profile", label: "Профиль" },
          { value: "farm", label: "Ферма" },
          { value: "dict", label: "Справочники" },
          { value: "ids", label: "Идентификаторы" },
          { value: "import", label: "Импорт" },
          { value: "ai", label: "ИИ-провайдер" },
          { value: "roles", label: "Роли и доступ" },
        ]}
      />
      <div className="mt-5">
        {!data ? (
          <Skeleton className="h-60" />
        ) : tab === "profile" ? (
          <div className="card card-pad max-w-2xl">
            <dl className="grid grid-cols-2 gap-4 text-[13.5px]">
              <div>
                <dt className="text-[12px] text-ink-3">Имя</dt>
                <dd className="font-medium">{user?.full_name}</dd>
              </div>
              <div>
                <dt className="text-[12px] text-ink-3">Логин</dt>
                <dd className="font-mono">{user?.username}</dd>
              </div>
              <div>
                <dt className="text-[12px] text-ink-3">Должность</dt>
                <dd>{user?.position}</dd>
              </div>
              <div>
                <dt className="text-[12px] text-ink-3">Роль</dt>
                <dd>
                  <Pill tone="accent">{user?.role_labels.join(", ")}</Pill>
                </dd>
              </div>
            </dl>
            <div className="mt-5 border-t border-line pt-4">
              <div className="eyebrow mb-2">Ваши права</div>
              <div className="flex flex-wrap gap-1.5">
                {user?.permissions.map((p) => (
                  <span key={p} className="rounded-md bg-sunken px-2 py-0.5 font-mono text-[11.5px] text-ink-2">
                    {p}
                  </span>
                ))}
              </div>
            </div>
          </div>
        ) : tab === "farm" ? (
          <div className="card card-pad max-w-2xl space-y-4">
            {!data.can_edit && (
              <div className="flex items-center gap-2 rounded-xl bg-sunken p-3 text-[13px] text-ink-2">
                <Lock size={14} /> Изменять настройки фермы может руководитель.
              </div>
            )}
            <Field label="Название хозяйства">
              <input className="input" disabled={!data.can_edit} value={farm.farm_name} onChange={(e) => setFarm({ ...farm, farm_name: e.target.value })} />
            </Field>
            <Field label="Регион">
              <input className="input" disabled={!data.can_edit} value={farm.farm_region} onChange={(e) => setFarm({ ...farm, farm_region: e.target.value })} />
            </Field>
            <Field label="Порог СОМК для оповещений, тыс./мл">
              <input className="input w-40" disabled={!data.can_edit} inputMode="numeric" value={farm.scc_threshold} onChange={(e) => setFarm({ ...farm, scc_threshold: e.target.value })} />
            </Field>
            {data.can_edit && (
              <button
                className="btn btn-primary"
                onClick={async () => {
                  try {
                    await api("/api/settings", { method: "PUT", body: { ...farm, scc_threshold: Number(farm.scc_threshold) } });
                    toast({ kind: "success", title: "Настройки сохранены" });
                    reload();
                  } catch (e) {
                    toast({ kind: "error", title: "Ошибка", text: (e as ApiError).message });
                  }
                }}
              >
                Сохранить
              </button>
            )}
          </div>
        ) : tab === "dict" ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="card overflow-hidden">
              <div className="px-5 pt-4 pb-2">
                <h3 className="section-title">Технологические группы</h3>
                <p className="text-[12.5px] text-ink-3">Исходные варианты названий приводятся к каноническим</p>
              </div>
              <table className="table dense">
                <thead>
                  <tr>
                    <th>Код</th>
                    <th>Группа</th>
                    <th>Категория</th>
                  </tr>
                </thead>
                <tbody>
                  {data.dictionaries.groups.map((g) => (
                    <tr key={g.code}>
                      <td className="font-mono text-[12px] text-ink-3">{g.code}</td>
                      <td className="font-medium">{g.name}</td>
                      <td className="text-ink-2">{CAT[g.category] || g.category}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="card overflow-hidden">
              <div className="px-5 pt-4 pb-2">
                <h3 className="section-title">Породы и синонимы</h3>
              </div>
              <table className="table dense">
                <thead>
                  <tr>
                    <th>Порода</th>
                    <th>Распознаваемые варианты</th>
                  </tr>
                </thead>
                <tbody>
                  {data.dictionaries.breeds.map((b) => (
                    <tr key={b.code}>
                      <td className="font-medium">{b.name}</td>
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
              Шаблон корректного ИНЖ: <code className="rounded bg-sunken px-1.5 py-0.5 font-mono">{data.identifiers.inzh_pattern}</code> (переменная окружения INZH_PATTERN)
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
            <div>Максимальный размер файла: {data.import.max_upload_mb} МБ</div>
            <div>Листы: {data.import.sheets.join(", ")}</div>
            <div>Форматы дат: {data.import.date_formats.join(", ")}</div>
            <div>{data.import.idempotency}</div>
          </div>
        ) : tab === "ai" ? (
          <div className="card card-pad max-w-3xl space-y-3 text-[13.5px]">
            <div className="flex items-center gap-2">
              Статус: <Pill tone={data.ai.enabled ? "ok" : "neutral"}>{data.ai.enabled ? `Подключено: ${data.ai.provider} · ${data.ai.model}` : "Внешняя LLM не подключена — используется встроенный разбор запросов"}</Pill>
            </div>
            <div>Провайдер: {data.ai.provider} · ключ {data.ai.key_configured ? "задан" : "не задан"}</div>
            <div>Тайм-аут запроса к БД: {data.ai.query_timeout_ms} мс · лимит строк: {data.ai.max_rows}</div>
            <p className="text-ink-2">{data.ai.note}</p>
          </div>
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
                  <h3 className="section-title">Пользователи</h3>
                </div>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Логин</th>
                      <th>Имя</th>
                      <th>Должность</th>
                      <th>Роль</th>
                      <th>Последний вход</th>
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
