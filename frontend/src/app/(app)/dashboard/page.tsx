"use client";

import { ArrowUpRight, ChevronRight, FileDown, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { BarList, TrendChart } from "@/components/charts/Charts";
import { Pill, SeverityDot } from "@/components/ui/Badges";
import { ErrorState, PageHeader, Seg, Skeleton, Stat } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtDateTime, fmtNum, plural, SEVERITY_LABEL } from "@/lib/format";
import { msg, msgMap, tData, useI18n } from "@/i18n";

type Group = { id: number | null; name: string; category: string; count: number };
type Dash = {
  as_of: string;
  kpis: Record<string, number>;
  groups: Group[];
  statuses: { status: string; label: string; count: number }[];
  productivity: { month: string; avg_milk: number; avg_fat: number; avg_protein: number; avg_scc: number; tests: number; cows: number; share_scc_over_200: number }[];
  alerts: { kind: string; code?: string; severity: string; title: string; count: number; href: string }[];
  recent_events: { date: string; type: string; title: string; text: string; animal_id: number }[];
  recent_actions: { at: string; user: string; action: string; entity: string; entity_id: string }[];
  data_quality: { by_severity: Record<string, number>; by_category: Record<string, number>; open_total: number } | null;
  dataset: { is_demo: boolean; last_import: string | null; last_import_at: string | null };
};
type Repro = { year: number; inseminations: number; diagnosed: number; pregnant: number; conception_rate: number | null; awaiting_diagnosis: number };

const METRICS = [
  { key: "avg_milk", label: msg("Удой"), unit: msg("кг"), digits: 1 },
  { key: "avg_fat", label: msg("Жир"), unit: "%", digits: 2 },
  { key: "avg_protein", label: msg("Белок"), unit: "%", digits: 2 },
  { key: "avg_scc", label: msg("СОМК"), unit: msg("тыс./мл"), digits: 0 },
] as const;

/** Herd composition by technological-group category (from the group dictionary, not guessed). */
const CATEGORIES = [
  { key: "lactating", label: msg("Дойное стадо"), color: "var(--chart-1)" },
  { key: "dry", label: msg("Сухостой"), color: "var(--chart-2)" },
  { key: "heifer", label: msg("Тёлки и нетели"), color: "var(--chart-3)" },
  { key: "young", label: msg("Молодняк"), color: "var(--bar-to)" },
  { key: "hospital", label: msg("Госпиталь"), color: "var(--chart-5)" },
  { key: "other", label: msg("Без группы"), color: "var(--chart-4)" },
];

const ACTION_LABEL: Record<string, string> = msgMap({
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
  "restriction.extend": "Изменение срока ограничения",
  "restriction.cancel": "Отмена ограничения",
  "anomaly.update": "Проверка данных",
  "anomaly.bulk": "Проверка данных",
  "identity.resolve": "Сопоставление события",
  "import.run": "Импорт Excel",
  "dataset.purge_demo": "Удаление демо-данных",
  "passport.pdf": "PDF-паспорт",
  "registry.export": "Экспорт реестра",
});

const STATUS_COLOR: Record<string, string> = {
  active: "var(--chart-1)",
  sold: "var(--chart-2)",
  culled: "var(--chart-3)",
  dead: "var(--chart-5)",
  departed: "var(--chart-4)",
};

export default function Dashboard() {
  const { t, locale } = useI18n();
  const { user, can } = useAuth();
  const router = useRouter();
  const [months, setMonths] = useState<"12" | "24" | "60">("12");
  const [metric, setMetric] = useState<(typeof METRICS)[number]["key"]>("avg_milk");
  const { data, error, reload } = useApi<Dash>(`/api/herd/dashboard?months=${months}`, { keepPrevious: true });
  const repro = useApi<Repro>(can("reproduction:read") ? "/api/reproduction/summary" : null);
  const [busy, setBusy] = useState(false);
  const hour = new Date().getHours();
  const greet = hour < 5 ? t("Доброй ночи") : hour < 12 ? t("Доброе утро") : hour < 18 ? t("Добрый день") : t("Добрый вечер");
  const firstName = user?.full_name?.trim().split(/\s+/)[0];
  if (error) return <ErrorState error={error} retry={reload} />;
  const k = data?.kpis;
  const m = METRICS.find((x) => x.key === metric)!;
  const activeTotal = data?.groups.reduce((s, g) => s + g.count, 0) || 0;
  const report = async () => {
    setBusy(true);
    try {
      await download("/api/reports/herd", "herd.pdf");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="anim-fade-up">
      <PageHeader
        eyebrow={new Date().toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" })}
        title={firstName ? `${greet}, ${firstName}` : greet}
        description={data ? <>{t("Сводка по стаду по учётным данным · последняя дата записей {as_of}", { as_of: fmtDate(data.as_of) })}</> : t("Загрузка сводки…")}
        actions={
          can("reports:read") && (
            <button className="btn btn-contrast" onClick={report} disabled={busy}>
              <FileDown size={15} /> {busy ? t("Формируем…") : t("Отчёт по стаду")}
            </button>
          )
        }
      />

      {/* ------------------------------------------------------------------ KPIs
          Source of truth: GET /api/herd/dashboard → backend/app/services/analytics.py::dashboard().
          All tiles are counts/aggregates of database records on data.as_of (the last recorded event date, capped at the
          farm's today) — not ML predictions. Definitions, filters and caveats per tile: docs/metrics.md
          (e.g. "Дойные коровы" = active females with ≥ 1 calving record; "Тёлки" = active females without calvings, older
          than 91 days; "Отёлы за 30 дней" = calvings in (as_of − 30, as_of]; "Ограничения на молоко" = active restrictions
          without a passed end date). Role filtering happens server-side (productivity/quality blocks may be empty). */}
      <div className="grid gap-3 lg:grid-cols-12">
        {!k || !data ? (
          <>
            <Skeleton className="h-[204px] rounded-[var(--r-xl)] lg:col-span-5" />
            <div className="grid grid-cols-2 gap-3 lg:col-span-7">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[96px] rounded-[var(--r-xl)]" />
              ))}
            </div>
          </>
        ) : (
          <>
            <HerdTotal total={k.active} groups={data.groups} />
            <div className="grid grid-cols-2 gap-3 lg:col-span-7">
              <Stat label={t("Дойные коровы")} value={fmtNum(k.dairy_cows)} hint={t("в лактации {lactating} · сухостой {dry}", { lactating: fmtNum(k.lactating), dry: fmtNum(k.dry) })} href="/animals?status=active&sex=F" />
              <Stat label={t("Тёлки")} value={fmtNum(k.heifers)} hint={t("самки без отёлов, старше 3 мес.")} href="/animals?status=active&sex=F" />
              <Stat label={t("Телята")} value={fmtNum(k.calves)} hint={t("рождены за последние 3 месяца")} />
              <Stat label={t("В госпитале")} value={fmtNum(k.hospital)} hint={t("текущая группа «Госпиталь»")} tone={k.hospital > 0 ? "warn" : undefined} href="/animals?status=active" />
            </div>
          </>
        )}
      </div>

      {k && data && (
        <div className="card mt-3 grid grid-cols-2 divide-line-soft sm:grid-cols-4 sm:divide-x">
          <Metric label={t("Отёлы за 30 дней")} value={fmtNum(k.recent_calvings)} hint={t("по {as_of}", { as_of: fmtDate(data.as_of) })} href={can("calvings:read") ? "/calvings" : undefined} />
          <Metric
            label={t("Ограничения на молоко")}
            value={fmtNum(k.active_restrictions)}
            hint={k.active_restrictions ? t("молоко не в общий сбор") : t("действующих нет")}
            tone={k.active_restrictions ? "warn" : undefined}
            href="/milk-safety"
          />
          {data.data_quality ? (
            <Metric label={t("Животных с замечаниями")} value={fmtNum(k.dq_animals)} hint={t("открытые замечания к данным")} href="/quality" />
          ) : (
            <Metric label={t("Сухостой")} value={fmtNum(k.dry)} hint={t("группы категории «сухостой»")} />
          )}
          <Metric
            label={t("Источник данных")}
            value={data.dataset.is_demo ? t("Демо") : data.dataset.last_import ? t("Импорт") : "—"}
            hint={data.dataset.last_import_at ? t("загрузка {last_import_at}", { last_import_at: fmtDateTime(data.dataset.last_import_at) }) : t("импортов ещё не было")}
            tone={data.dataset.is_demo ? "warn" : undefined}
            href={can("import:run") ? "/import" : undefined}
          />
        </div>
      )}

      {/* ------------------------------------------------------------------ structure */}
      <div className="mt-6 grid gap-4 xl:grid-cols-12">
        <section className="card card-pad xl:col-span-7">
          <div className="mb-4 flex items-start justify-between gap-3">
            <div>
              <h2 className="section-title">{t("Структура стада")}</h2>
              <p className="mt-0.5 text-[12.5px] text-ink-3">{t("По технологическим группам · животные «В стаде» · всего {activeTotal}", { activeTotal: fmtNum(activeTotal) })}</p>
            </div>
            {can("analytics:read") && (
              <Link href="/analytics" className="btn btn-ghost btn-sm">
                {t("Аналитика")}{" "}<ChevronRight size={14} />
              </Link>
            )}
          </div>
          {data ? (
            <BarList
              total={activeTotal}
              items={data.groups.map((g) => ({ label: tData(g.name), value: g.count, key: g.id ?? undefined, muted: g.id === null }))}
              onClick={(id) => id && router.push(`/animals?group_id=${id}&status=active`)}
            />
          ) : (
            <Skeleton className="h-[340px]" />
          )}
        </section>

        <section className="card card-pad xl:col-span-5">
          <h2 className="section-title">{t("Статусы животных")}</h2>
          <p className="mt-0.5 mb-5 text-[12.5px] text-ink-3">{t("Все записи реестра, включая выбывших")}</p>
          {data ? (
            <>
              <StatusBar statuses={data.statuses} />
              <ul className="mt-5 space-y-0.5">
                {data.statuses.map((s) => {
                  const total = data.statuses.reduce((a, x) => a + x.count, 0) || 1;
                  return (
                    <li key={s.status}>
                      <Link href={`/animals?status=${s.status}`} className="flex items-center justify-between rounded-[10px] px-2 py-2 text-[13.5px] hover:bg-fill">
                        <span className="flex items-center gap-2.5 text-ink-2">
                          <span className="size-2 rounded-full" style={{ background: STATUS_COLOR[s.status] }} />
                          {tData(s.label)}
                        </span>
                        <span className="flex items-baseline gap-3">
                          <span className="tnum font-medium">{fmtNum(s.count)}</span>
                          <span className="tnum w-11 text-right text-[12px] text-ink-3">{fmtNum((100 * s.count) / total, 1)}%</span>
                        </span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </>
          ) : (
            <Skeleton className="h-[260px]" />
          )}
        </section>
      </div>

      {/* ------------------------------------------------------------------ productivity + attention */}
      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        {can("productivity:read") && (
          <section className="card card-pad xl:col-span-8">
            <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
              <div>
                {/* monthly means of valid control milkings (milk_measurements.is_valid) — analytics.monthly_productivity();
                    one test = one cow's daily yield on the test day, not the farm's total milk output */}
                <h2 className="section-title">{t("Продуктивность стада")}</h2>
                <p className="mt-0.5 text-[12.5px] text-ink-3">
                  {t("Среднее по контрольным дойкам за месяц · {v}, {unit}", { v: t(m.label).toLowerCase(), unit: t(m.unit) })}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Seg ariaLabel={t("Показатель")} value={metric} onChange={setMetric} options={METRICS.map((x) => ({ value: x.key, label: t(x.label) }))} />
                <Seg ariaLabel={t("Период")} value={months} onChange={setMonths} options={[{ value: "12", label: t("12 мес") }, { value: "24", label: t("24 мес") }, { value: "60", label: t("5 лет") }]} />
              </div>
            </div>
            {data ? (
              data.productivity.length ? (
                <>
                  <TrendChart
                    data={data.productivity}
                    dataKey={metric}
                    label={t(m.label)}
                    unit={t(m.unit)}
                    digits={m.digits}
                    height={260}
                    reference={metric === "avg_scc" ? { y: 200, label: t("200 тыс./мл") } : undefined}
                  />
                  <LatestMonth row={data.productivity[data.productivity.length - 1]} />
                </>
              ) : (
                <div className="py-16 text-center text-[13px] text-ink-3">{t("Нет контрольных доек за выбранный период")}</div>
              )
            ) : (
              <Skeleton className="h-[260px]" />
            )}
          </section>
        )}

        <section className={cx("card flex flex-col", can("productivity:read") ? "xl:col-span-4" : "xl:col-span-12")}>
          <div className="flex items-center justify-between px-5 pt-5 pb-2 sm:px-6">
            <h2 className="section-title">{t("Требует внимания")}</h2>
            {can("quality:read") && (
              <Link href="/quality" className="text-[12.5px] text-ink-3 hover:text-ink">
                {t("Все")}
              </Link>
            )}
          </div>
          <ul className="flex-1 px-2.5 pb-3">
            {!data && Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="mx-3 my-3 h-8" />)}
            {data?.alerts.length === 0 && <li className="px-3 py-10 text-center text-[13px] text-ink-3">{t("Открытых сигналов нет")}</li>}
            {data?.alerts.map((a) => (
              <li key={a.title + a.severity}>
                <Link href={a.href} className="flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-fill">
                  {a.kind === "restriction" ? <ShieldAlert size={15} className="shrink-0 text-warn" /> : <SeverityDot severity={a.severity} />}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium">{tData(a.title)}</span>
                    <span className="text-[11.5px] text-ink-3">{a.kind === "restriction" ? t("Безопасность молока") : SEVERITY_LABEL[a.severity]}</span>
                  </span>
                  <span className="tnum text-[13px] font-semibold">{fmtNum(a.count)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* ------------------------------------------------------------------ reproduction + quality */}
      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        {can("reproduction:read") && (
          <section className="card card-pad xl:col-span-5">
            <div className="mb-4 flex items-start justify-between">
              <div>
                {/* GET /api/reproduction/summary: conception rate = pregnant / inseminations with an ultrasound result
                    (inseminations without a result are excluded, never assumed open); see docs/metrics.md */}
                <h2 className="section-title">{t("Воспроизводство")}</h2>
                <p className="mt-0.5 text-[12.5px] text-ink-3">{repro.data ? t("{year} год, по журналу осеменений", { year: repro.data.year }) : t("Загрузка…")}</p>
              </div>
              <Link href="/reproduction" className="btn btn-ghost btn-sm">
                {t("Журнал")}{" "}<ChevronRight size={14} />
              </Link>
            </div>
            {repro.data ? (
              <div className="grid grid-cols-2 gap-x-6 gap-y-5">
                <Figure label={t("Осеменений")} value={fmtNum(repro.data.inseminations)} />
                <Figure label={t("С результатом УЗИ")} value={fmtNum(repro.data.diagnosed)} />
                <Figure
                  label={t("Оплодотворяемость")}
                  value={repro.data.conception_rate != null ? `${fmtNum(repro.data.conception_rate, 1)}%` : "—"}
                  hint={repro.data.conception_rate != null ? t("{pregnant} стельных из {diagnosed}", { pregnant: fmtNum(repro.data.pregnant), diagnosed: fmtNum(repro.data.diagnosed) }) : t("нет осеменений с УЗИ")}
                />
                <Figure
                  label={t("Ждут УЗИ")}
                  value={fmtNum(repro.data.awaiting_diagnosis)}
                  hint={t("28–90 дней после осеменения")}
                  tone={repro.data.awaiting_diagnosis ? "warn" : undefined}
                />
              </div>
            ) : repro.error ? (
              <ErrorState error={repro.error} retry={repro.reload} />
            ) : (
              <Skeleton className="h-[150px]" />
            )}
          </section>
        )}
        <section className={cx("card card-pad", can("reproduction:read") ? "xl:col-span-7" : "xl:col-span-12")}>
          {data?.data_quality ? (
            <>
              <div className="flex items-start justify-between">
                <div>
                  <h2 className="section-title">{t("Качество данных")}</h2>
                  <p className="mt-0.5 text-[12.5px] text-ink-3">{t("Открытые замечания центра контроля данных")}</p>
                </div>
                <Link href="/quality" className="btn btn-ghost btn-sm">
                  {t("Открыть")}{" "}<ChevronRight size={14} />
                </Link>
              </div>
              <div className="mt-4 flex items-baseline gap-2">
                <span className="tnum text-[32px] leading-none font-semibold tracking-[-0.025em]">{fmtNum(data.data_quality.open_total)}</span>
                <span className="text-[13px] text-ink-3">
                  {plural(data.data_quality.open_total, t("замечание"), t("замечания"), t("замечаний"))}{" "}{t("· у {dq_animals} животных", { dq_animals: fmtNum(k?.dq_animals) })}
                </span>
              </div>
              <div className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {(["critical", "high", "medium", "low"] as const).map((s) => (
                  <Link key={s} href={`/quality?severity=${s}`} className="rounded-xl bg-fill px-3.5 py-3 transition-colors hover:bg-fill-strong">
                    <div className="flex items-center gap-1.5 text-[12px] text-ink-2">
                      <SeverityDot severity={s} />
                      {SEVERITY_LABEL[s]}
                    </div>
                    <div className="tnum mt-1.5 text-[19px] font-semibold">{fmtNum(data.data_quality!.by_severity[s] || 0)}</div>
                  </Link>
                ))}
              </div>
            </>
          ) : data ? (
            <div className="flex h-full flex-col items-center justify-center py-8 text-center text-[13px] text-ink-3">
              {t("Сведения о качестве данных доступны зоотехнику, ветврачу и руководителю.")}
            </div>
          ) : (
            <Skeleton className="h-[180px]" />
          )}
        </section>
      </div>

      {/* ------------------------------------------------------------------ activity */}
      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        <section className={cx("card", data?.recent_actions.length ? "xl:col-span-7" : "xl:col-span-12")}>
          <div className="px-5 pt-5 pb-2 sm:px-6">
            <h2 className="section-title">{t("Последние события стада")}</h2>
            <p className="mt-0.5 text-[12.5px] text-ink-3">{t("Отёлы, выбытие и переводы в госпиталь по журналам")}</p>
          </div>
          <ul className="px-2.5 pb-3">
            {!data && Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="mx-3 my-3 h-8" />)}
            {data?.recent_events.length === 0 && <li className="px-3 py-8 text-center text-[13px] text-ink-3">{t("Событий пока нет")}</li>}
            {data?.recent_events.map((e, i) => (
              <li key={i}>
                <Link href={`/animals/${e.animal_id}`} className="group flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-fill">
                  <span className="tnum w-[78px] shrink-0 text-[12.5px] text-ink-3">{fmtDate(e.date)}</span>
                  <Pill tone={e.type === "calving" ? "accent" : e.type === "departure" ? "neutral" : "warn"}>{tData(e.title)}</Pill>
                  <span className="truncate text-[13px] text-ink-2">{e.text}</span>
                  <ArrowUpRight size={14} className="ml-auto shrink-0 text-ink-3 opacity-0 transition-opacity group-hover:opacity-100" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
        {!!data?.recent_actions.length && (
          <section className="card card-pad xl:col-span-5">
            <div className="flex items-start justify-between">
              <div>
                <h2 className="section-title">{t("Действия сотрудников")}</h2>
                <p className="mt-0.5 text-[12.5px] text-ink-3">{t("Из журнала аудита")}</p>
              </div>
              <Link href="/audit" className="btn btn-ghost btn-sm">
                {t("Журнал")}{" "}<ChevronRight size={14} />
              </Link>
            </div>
            <ul className="mt-3 space-y-2.5 text-[13px]">
              {data.recent_actions.slice(0, 6).map((a, i) => (
                <li key={i} className="flex justify-between gap-3">
                  <span className="truncate text-ink-2">
                    <span className="font-medium text-ink">{a.user}</span> · {ACTION_LABEL[a.action] || a.action}
                  </span>
                  <span className="tnum shrink-0 text-[12px] text-ink-3">{fmtDateTime(a.at)}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

function HerdTotal({ total, groups }: { total: number; groups: Group[] }) {
  const { t } = useI18n();
  const byCat = CATEGORIES.map((c) => ({ ...c, count: groups.filter((g) => (g.id === null ? "other" : g.category) === c.key).reduce((s, g) => s + g.count, 0) })).filter(
    (c) => c.count > 0,
  );
  const sum = byCat.reduce((s, c) => s + c.count, 0) || 1;
  return (
    <Link href="/animals?status=active" className="card card-pad flex flex-col justify-between transition-colors hover:bg-surface-2 lg:col-span-5">
      <div>
        <div className="flex items-center justify-between">
          <span className="text-[13px] font-medium text-ink-2">{t("Поголовье в стаде")}</span>
          <span className="pill bg-accent-soft text-accent-soft-ink pill-dot">{t("статус «В стаде»")}</span>
        </div>
        <div className="tnum mt-3 text-[52px] leading-none font-semibold tracking-[-0.04em]">{fmtNum(total)}</div>
        <div className="mt-2 text-[12.5px] text-ink-3">{plural(total, t("голова"), t("головы"), t("голов"))}{" "}{t("по реестру, без выбывших")}</div>
      </div>
      <div className="mt-6">
        <div className="flex h-2.5 gap-[3px] overflow-hidden rounded-full" role="img" aria-label={t("Состав стада по категориям групп")}>
          {byCat.map((c) => (
            <span key={c.key} style={{ width: `${(100 * c.count) / sum}%`, background: c.color }} title={`${t(c.label)}: ${c.count}`} />
          ))}
        </div>
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-[12px] text-ink-2">
          {byCat.map((c) => (
            <span key={c.key} className="inline-flex items-center gap-1.5">
              <span className="size-2 rounded-full" style={{ background: c.color }} />
              {t(c.label)} <span className="tnum text-ink-3">{fmtNum(c.count)}</span>
            </span>
          ))}
        </div>
      </div>
    </Link>
  );
}

function Metric({ label, value, hint, tone, href }: { label: string; value: string; hint?: string; tone?: "warn"; href?: string }) {
  const body = (
    <>
      <div className="text-[12.5px] text-ink-2">{label}</div>
      <div className={cx("tnum mt-1.5 text-[20px] leading-none font-semibold tracking-[-0.02em]", tone === "warn" && "text-warn")}>{value}</div>
      {hint && <div className="mt-1.5 truncate text-[12px] text-ink-3">{hint}</div>}
    </>
  );
  const cls = "block px-5 py-4 transition-colors first:rounded-l-[var(--r-xl)] last:rounded-r-[var(--r-xl)]";
  return href ? (
    <Link href={href} className={cx(cls, "hover:bg-surface-2")}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function Figure({ label, value, hint, tone }: { label: string; value: string; hint?: string; tone?: "warn" }) {
  return (
    <div>
      <div className="text-[12.5px] text-ink-2">{label}</div>
      <div className={cx("tnum mt-1 text-[24px] leading-none font-semibold tracking-[-0.02em]", tone === "warn" && "text-warn")}>{value}</div>
      {hint && <div className="mt-1.5 text-[12px] text-ink-3">{hint}</div>}
    </div>
  );
}

function LatestMonth({ row }: { row: Dash["productivity"][number] }) {
  const { t, locale } = useI18n();
  return (
    <div className="mt-4 grid grid-cols-2 gap-3 border-t border-line-soft pt-4 sm:grid-cols-5">
      {[
        { l: t("Удой"), v: t("{avg_milk} кг", { avg_milk: fmtNum(row.avg_milk, 1) }) },
        { l: t("Жир"), v: `${fmtNum(row.avg_fat, 2)}%` },
        { l: t("Белок"), v: `${fmtNum(row.avg_protein, 2)}%` },
        { l: t("СОМК > 200"), v: row.share_scc_over_200 != null ? `${fmtNum(row.share_scc_over_200, 1)}%` : "—" },
        { l: t("Доек / коров"), v: `${fmtNum(row.tests)} / ${fmtNum(row.cows)}` },
      ].map((x) => (
        <div key={x.l}>
          <div className="text-[11.5px] text-ink-3">{x.l}</div>
          <div className="tnum mt-0.5 text-[14px] font-medium">{x.v}</div>
        </div>
      ))}
      <div className="col-span-full -mt-1 text-[11.5px] text-ink-3">{t("Последний месяц с данными: {v}", { v: new Date(row.month + "-01").toLocaleDateString(locale, { month: "long", year: "numeric" }) })}</div>
    </div>
  );
}

function StatusBar({ statuses }: { statuses: { status: string; label: string; count: number }[] }) {
  const { t } = useI18n();
  const total = statuses.reduce((s, x) => s + x.count, 0) || 1;
  return (
    <div className="flex h-2.5 w-full gap-[3px] overflow-hidden rounded-full" role="img" aria-label={t("Распределение по статусам")}>
      {statuses
        .filter((s) => s.count > 0)
        .map((s) => (
          <div key={s.status} title={`${tData(s.label)}: ${s.count}`} style={{ width: `${(100 * s.count) / total}%`, background: STATUS_COLOR[s.status] }} />
        ))}
    </div>
  );
}
