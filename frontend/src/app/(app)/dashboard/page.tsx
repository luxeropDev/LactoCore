"use client";

import { AlertTriangle, ArrowUpRight, Baby, ChevronRight, FileDown, HeartPulse, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { BarList, TrendChart } from "@/components/charts/Charts";
import { Pill, SeverityDot } from "@/components/ui/Badges";
import { ErrorState, PageHeader, Seg, Skeleton, Stat } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtDateTime, fmtNum, SEVERITY_LABEL } from "@/lib/format";

type Dash = {
  as_of: string;
  kpis: Record<string, number>;
  groups: { id: number | null; name: string; category: string; count: number }[];
  statuses: { status: string; label: string; count: number }[];
  productivity: { month: string; avg_milk: number; avg_fat: number; avg_protein: number; avg_scc: number; tests: number; cows: number; share_scc_over_200: number }[];
  alerts: { kind: string; code?: string; severity: string; title: string; count: number; href: string }[];
  recent_events: { date: string; type: string; title: string; text: string; animal_id: number }[];
  recent_actions: { at: string; user: string; action: string; entity: string; entity_id: string }[];
  data_quality: { by_severity: Record<string, number>; by_category: Record<string, number>; open_total: number } | null;
  dataset: { is_demo: boolean; last_import: string | null; last_import_at: string | null };
};

const METRICS = [
  { key: "avg_milk", label: "Удой", unit: "кг", digits: 1 },
  { key: "avg_fat", label: "Жир", unit: "%", digits: 2 },
  { key: "avg_protein", label: "Белок", unit: "%", digits: 2 },
  { key: "avg_scc", label: "СОМК", unit: "тыс./мл", digits: 0 },
] as const;

const ACTION_LABEL: Record<string, string> = {
  "animal.create": "Регистрация животного",
  "animal.update": "Изменение реестра",
  "movement.create": "Перевод в группу",
  "calving.create": "Регистрация отёла",
  "insemination.create": "Осеменение",
  "ultrasound.create": "Результат УЗИ",
  "milk.create": "Контрольная дойка",
  "vet_record.create": "Ветеринарная запись",
  "vet_record.update": "Изменение ветзаписи",
  "departure.create": "Выбытие",
  "restriction.create": "Ограничение на молоко",
  "restriction.lift": "Снятие ограничения",
  "anomaly.update": "Проверка данных",
  "anomaly.bulk": "Проверка данных",
  "import.run": "Импорт Excel",
  "passport.pdf": "PDF-паспорт",
  "registry.export": "Экспорт реестра",
};

export default function Dashboard() {
  const { user, can } = useAuth();
  const router = useRouter();
  const [months, setMonths] = useState<"12" | "24" | "60">("12");
  const [metric, setMetric] = useState<(typeof METRICS)[number]["key"]>("avg_milk");
  const { data, error, reload } = useApi<Dash>(`/api/herd/dashboard?months=${months}`, { keepPrevious: true });
  const hour = new Date().getHours();
  const greet = hour < 5 ? "Доброй ночи" : hour < 12 ? "Доброе утро" : hour < 18 ? "Добрый день" : "Добрый вечер";
  if (error) return <ErrorState error={error} retry={reload} />;
  const k = data?.kpis;
  const m = METRICS.find((x) => x.key === metric)!;
  const activeTotal = data?.groups.reduce((s, g) => s + g.count, 0) || 0;
  return (
    <div className="anim-fade-up">
      <PageHeader
        eyebrow={new Date().toLocaleDateString("ru-RU", { weekday: "long", day: "numeric", month: "long" })}
        title={`${greet}, ${user?.full_name.split(" ")[0]}`}
        description={data ? <>Сводка по стаду на основе учётных данных. Последняя дата записей — {fmtDate(data.as_of)}.</> : "Загрузка сводки…"}
        actions={
          can("reports:read") && (
            <button className="btn btn-secondary" onClick={() => download("/api/reports/herd", "herd.pdf")}>
              <FileDown size={15} /> Отчёт по стаду
            </button>
          )
        }
      />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {!k
          ? Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-[110px] rounded-[var(--r-xl)]" />)
          : [
              <Stat key="a" label="Поголовье в стаде" value={fmtNum(k.active)} hint="статус «В стаде»" href="/animals?status=active" />,
              <Stat key="b" label="Дойные коровы" value={fmtNum(k.dairy_cows)} hint={`в лактации ${k.lactating} · сухостой ${k.dry}`} href="/animals?status=active&sex=F" />,
              <Stat key="c" label="Тёлки" value={fmtNum(k.heifers)} hint="без отёлов, старше 3 мес." />,
              <Stat key="d" label="Телята" value={fmtNum(k.calves)} hint="до 3 месяцев" />,
              <Stat key="e" label="В госпитале" value={fmtNum(k.hospital)} hint="группа «Госпиталь»" icon={<HeartPulse size={15} />} href="/animals?status=active" />,
              <Stat key="f" label="Отёлы за 30 дней" value={fmtNum(k.recent_calvings)} hint={`до ${fmtDate(data.as_of)}`} icon={<Baby size={15} />} href="/calvings" />,
            ]}
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        <section className="card card-pad xl:col-span-7">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="section-title">Структура стада по технологическим группам</h2>
              <p className="text-[12.5px] text-ink-3">Животные со статусом «В стаде» · всего {fmtNum(activeTotal)}</p>
            </div>
            <Link href="/analytics" className="btn btn-ghost btn-sm">
              Аналитика <ChevronRight size={14} />
            </Link>
          </div>
          {data ? (
            <BarList items={data.groups.map((g) => ({ label: g.name, value: g.count, key: g.id ?? undefined }))} onClick={(id) => id && router.push(`/animals?group_id=${id}&status=active`)} />
          ) : (
            <Skeleton className="h-[300px]" />
          )}
        </section>

        <section className="card card-pad xl:col-span-5">
          <h2 className="section-title">Статусы животных</h2>
          <p className="mb-4 text-[12.5px] text-ink-3">Все записи реестра, включая выбывших</p>
          {data ? (
            <>
              <StatusBar statuses={data.statuses} />
              <ul className="mt-4 divide-y divide-line">
                {data.statuses.map((s) => (
                  <li key={s.status}>
                    <Link href={`/animals?status=${s.status}`} className="flex items-center justify-between py-2.5 text-[13.5px] hover:text-ink">
                      <span className="flex items-center gap-2.5 text-ink-2">
                        <span className="size-2.5 rounded-[3px]" style={{ background: STATUS_COLOR[s.status] }} />
                        {s.label}
                      </span>
                      <span className="tnum font-medium">{fmtNum(s.count)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <Skeleton className="h-[260px]" />
          )}
        </section>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        {can("productivity:read") && (
          <section className="card card-pad xl:col-span-8">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="section-title">Продуктивность стада</h2>
                <p className="text-[12.5px] text-ink-3">Среднее по контрольным дойкам за месяц · {m.label.toLowerCase()}, {m.unit}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Seg value={metric} onChange={setMetric} options={METRICS.map((x) => ({ value: x.key, label: x.label }))} />
                <Seg value={months} onChange={setMonths} options={[{ value: "12", label: "12 мес" }, { value: "24", label: "24 мес" }, { value: "60", label: "Всё" }]} />
              </div>
            </div>
            {data ? (
              data.productivity.length ? (
                <TrendChart data={data.productivity} dataKey={metric} label={m.label} unit={m.unit} digits={m.digits} height={250}
                  reference={metric === "avg_scc" ? { y: 200, label: "200 тыс./мл" } : undefined} />
              ) : (
                <div className="py-16 text-center text-[13px] text-ink-3">Нет контрольных доек за период</div>
              )
            ) : (
              <Skeleton className="h-[250px]" />
            )}
          </section>
        )}

        <section className={cx("card flex flex-col", can("productivity:read") ? "xl:col-span-4" : "xl:col-span-12")}>
          <div className="flex items-center justify-between px-5 pt-5 pb-2">
            <h2 className="section-title">Требует внимания</h2>
            {can("quality:read") && (
              <Link href="/quality" className="text-[12.5px] text-ink-3 hover:text-ink">
                Все
              </Link>
            )}
          </div>
          <ul className="flex-1 px-2 pb-3">
            {!data && Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="mx-3 my-3 h-8" />)}
            {data?.alerts.length === 0 && <li className="px-3 py-8 text-center text-[13px] text-ink-3">Открытых сигналов нет</li>}
            {data?.alerts.map((a) => (
              <li key={a.title + a.severity}>
                <Link href={a.href} className="flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-hover">
                  {a.kind === "restriction" ? <ShieldAlert size={16} className="shrink-0 text-warn" /> : <SeverityDot severity={a.severity} />}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium">{a.title}</span>
                    <span className="text-[11.5px] text-ink-3">{a.kind === "restriction" ? "Безопасность молока" : SEVERITY_LABEL[a.severity]}</span>
                  </span>
                  <span className="tnum text-[13px] font-semibold">{a.count}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        <section className="card xl:col-span-7">
          <div className="px-5 pt-5 pb-2">
            <h2 className="section-title">Последние события стада</h2>
            <p className="text-[12.5px] text-ink-3">Отёлы, выбытие и переводы в госпиталь по журналам</p>
          </div>
          <ul className="px-2 pb-3">
            {!data && Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="mx-3 my-3 h-8" />)}
            {data?.recent_events.map((e, i) => (
              <li key={i}>
                <Link href={`/animals/${e.animal_id}`} className="group flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-hover">
                  <span className="tnum w-[78px] shrink-0 text-[12.5px] text-ink-3">{fmtDate(e.date)}</span>
                  <Pill tone={e.type === "calving" ? "accent" : e.type === "departure" ? "neutral" : "warn"}>{e.title}</Pill>
                  <span className="truncate text-[13px] text-ink-2">{e.text}</span>
                  <ArrowUpRight size={14} className="ml-auto shrink-0 text-ink-3 opacity-0 group-hover:opacity-100" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
        <section className="card card-pad xl:col-span-5">
          {data?.data_quality ? (
            <>
              <div className="flex items-center justify-between">
                <h2 className="section-title">Качество данных</h2>
                <ShieldCheck size={16} className="text-ink-3" />
              </div>
              <div className="mt-3 flex items-end gap-2">
                <span className="tnum text-[30px] leading-none font-semibold">{fmtNum(data.data_quality.open_total)}</span>
                <span className="pb-0.5 text-[13px] text-ink-3">открытых замечаний · у {fmtNum(k?.dq_animals)} животных</span>
              </div>
              <div className="mt-4 grid grid-cols-4 gap-2">
                {(["critical", "high", "medium", "low"] as const).map((s) => (
                  <Link key={s} href={`/quality?severity=${s}`} className="rounded-xl border border-line px-3 py-2.5 hover:border-line-strong">
                    <div className="flex items-center gap-1.5 text-[11.5px] text-ink-3">
                      <SeverityDot severity={s} />
                      {SEVERITY_LABEL[s]}
                    </div>
                    <div className="tnum mt-1 text-[17px] font-semibold">{data.data_quality!.by_severity[s] || 0}</div>
                  </Link>
                ))}
              </div>
              <div className="mt-5 border-t border-line pt-4">
                <div className="eyebrow mb-2">Последние действия</div>
                <ul className="space-y-1.5 text-[12.5px]">
                  {data.recent_actions.length === 0 && <li className="text-ink-3">Действий пользователей пока нет</li>}
                  {data.recent_actions.slice(0, 4).map((a, i) => (
                    <li key={i} className="flex justify-between gap-3">
                      <span className="truncate text-ink-2">
                        <span className="font-medium text-ink">{a.user}</span> · {ACTION_LABEL[a.action] || a.action}
                      </span>
                      <span className="tnum shrink-0 text-ink-3">{fmtDateTime(a.at)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </>
          ) : data ? (
            <div className="flex h-full flex-col items-center justify-center py-8 text-center text-[13px] text-ink-3">
              <AlertTriangle size={18} className="mb-2" />
              Сведения о качестве данных доступны зоотехнику, ветврачу и руководителю.
            </div>
          ) : (
            <Skeleton className="h-[240px]" />
          )}
        </section>
      </div>
    </div>
  );
}

const STATUS_COLOR: Record<string, string> = {
  active: "var(--chart-1)",
  sold: "var(--chart-2)",
  culled: "var(--chart-3)",
  dead: "var(--crit)",
  departed: "var(--chart-4)",
};

function StatusBar({ statuses }: { statuses: { status: string; label: string; count: number }[] }) {
  const total = statuses.reduce((s, x) => s + x.count, 0) || 1;
  return (
    <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-full" role="img" aria-label="Распределение по статусам">
      {statuses
        .filter((s) => s.count > 0)
        .map((s) => (
          <div key={s.status} title={`${s.label}: ${s.count}`} style={{ width: `${(100 * s.count) / total}%`, background: STATUS_COLOR[s.status] }} />
        ))}
    </div>
  );
}
