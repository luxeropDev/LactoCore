"use client";

import { FileDown, Info } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { BarList, Bars, TrendChart } from "@/components/charts/Charts";
import { Pill } from "@/components/ui/Badges";
import { ErrorState, PageHeader, Seg, Skeleton } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useApi } from "@/hooks/useApi";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtDateTime, fmtMonth, fmtNum } from "@/lib/format";
import { useI18n } from "@/i18n";

type A = {
  as_of: string;
  years: number[];
  groups: { name: string; count: number }[];
  statuses: { label: string; count: number }[];
  breeds: { breed: string; count: number }[];
  age: { bucket: string; count: number }[];
  reproduction: { by_year: { year: number; inseminations: number; pregnant: number; diagnosed: number; conception_rate: number | null }[]; by_bull: { bull: string; inseminations: number; pregnant: number; conception_rate: number | null }[]; by_technician: { technician: string; inseminations: number; conception_rate: number | null }[] };
  calvings: { monthly: { month: string; calvings: number; complicated: number; twins: number }[]; course: { label: string; count: number }[]; calf_sex: { label: string; count: number; alive: number }[] };
  productivity: { monthly: { month: string; avg_milk: number; avg_scc: number }[]; by_lactation: { lactation: number; avg_milk: number; avg_scc: number; tests: number }[]; lactation_curve: { dim: number; avg_milk: number; tests: number }[] };
  veterinary: { by_category: { label: string; count: number }[]; top_diagnoses: { diagnosis: string; count: number }[]; monthly: { month: string; count: number }[] } | null;
  departures: { by_year: { year: number; sold: number; culled: number; dead: number }[]; reasons: { reason: string; count: number }[] };
  notes: string[];
};
type Tab = "herd" | "repro" | "calvings" | "milk" | "vet" | "departures" | "screening";

function Section({ title, sub, children, className }: { title: string; sub?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cx("card card-pad", className)}>
      <h3 className="section-title">{title}</h3>
      {sub && <p className="mb-3 text-[12.5px] text-ink-3">{sub}</p>}
      <div className={sub ? "" : "mt-3"}>{children}</div>
    </section>
  );
}

function Inner() {
  const { t } = useI18n();
  const sp = useSearchParams();
  const router = useRouter();
  const { can } = useAuth();
  const tab = (sp.get("tab") as Tab) || "herd";
  const [year, setYear] = useState("");
  const { data: d, error, reload } = useApi<A>(`/api/herd/analytics${year ? `?year=${year}` : ""}`, { keepPrevious: true });
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="anim-fade-up">
      <PageHeader
        title={t("Аналитика стада")}
        description={d ? t("Показатели рассчитаны по записям базы данных на {as_of}.", { as_of: fmtDate(d.as_of) }) : t("Загрузка…")}
        actions={
          d && (
            <select className="input w-auto" value={year} onChange={(e) => setYear(e.target.value)} aria-label={t("Год")}>
              <option value="">{t("Весь период")}</option>
              {d.years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
          )
        }
      />
      <Tabs
        value={tab}
        onChange={(t) => router.replace(`/analytics?tab=${t}`, { scroll: false })}
        tabs={[
          { value: "herd", label: t("Структура") },
          { value: "repro", label: t("Воспроизводство") },
          { value: "calvings", label: t("Отёлы") },
          { value: "milk", label: t("Продуктивность") },
          { value: "vet", label: t("Ветеринария"), hidden: !can("veterinary:read") },
          { value: "departures", label: t("Выбытие") },
          { value: "screening", label: t("Скрининг (XAI)"), hidden: !can("productivity:read") },
        ]}
      />
      <div className="mt-5">
        {!d ? (
          <Skeleton className="h-[420px]" />
        ) : tab === "herd" ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={t("Технологические группы")} sub={t("Активное поголовье")}>
              <BarList items={d.groups.map((g) => ({ label: g.name, value: g.count }))} />
            </Section>
            <div className="space-y-4">
              <Section title={t("Возраст")} sub={t("Активные животные, лет")}>
                <Bars data={d.age} xKey="bucket" series={[{ key: "count", label: t("Голов") }]} height={170} />
              </Section>
              <Section title={t("Породы")} sub={t("Активное поголовье")}>
                <BarList items={d.breeds.map((b) => ({ label: b.breed, value: b.count }))} color="var(--chart-2)" />
              </Section>
            </div>
          </div>
        ) : tab === "repro" ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={t("Оплодотворяемость по годам")} sub={t("Доля стельных среди осеменений с результатом УЗИ, %")}>
              <Bars data={d.reproduction.by_year.map((r) => ({ ...r, year: String(r.year) }))} xKey="year" series={[{ key: "conception_rate", label: t("Оплодотворяемость") }]} unit="%" height={210} />
            </Section>
            <Section title={t("Осеменения по годам")} sub={t("Все зарегистрированные осеменения")}>
              <Bars data={d.reproduction.by_year.map((r) => ({ ...r, year: String(r.year) }))} xKey="year" series={[{ key: "inseminations", label: t("Осеменений") }]} height={210} />
            </Section>
            <Section title={t("Быки-производители")} sub={t("Осеменения и оплодотворяемость (только с результатом УЗИ)")}>
              <table className="table dense">
                <thead>
                  <tr>
                    <th>{t("Бык")}</th>
                    <th style={{ textAlign: "right" }}>{t("Осеменений")}</th>
                    <th style={{ textAlign: "right" }}>{t("Стельных")}</th>
                    <th style={{ textAlign: "right" }}>{t("Оплодотв., %")}</th>
                  </tr>
                </thead>
                <tbody className="tnum">
                  {d.reproduction.by_bull.map((b) => (
                    <tr key={b.bull}>
                      <td>{b.bull}</td>
                      <td align="right">{b.inseminations}</td>
                      <td align="right">{b.pregnant}</td>
                      <td align="right">{fmtNum(b.conception_rate, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>
            <Section title={t("Осеменаторы")}>
              <table className="table dense">
                <thead>
                  <tr>
                    <th>{t("Осеменатор")}</th>
                    <th style={{ textAlign: "right" }}>{t("Осеменений")}</th>
                    <th style={{ textAlign: "right" }}>{t("Оплодотв., %")}</th>
                  </tr>
                </thead>
                <tbody className="tnum">
                  {d.reproduction.by_technician.map((t) => (
                    <tr key={t.technician}>
                      <td>{t.technician}</td>
                      <td align="right">{t.inseminations}</td>
                      <td align="right">{fmtNum(t.conception_rate, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-3 text-[12px] text-ink-3">{t("Различия между быками и осеменаторами — описательная статистика без поправки на сезон, возраст и лактацию.")}</p>
            </Section>
          </div>
        ) : tab === "calvings" ? (
          <div className="grid gap-4 lg:grid-cols-3">
            <Section title={t("Отёлы по месяцам")} sub={t("Все отёлы и отёлы с осложнениями")} className="lg:col-span-2">
              <Bars data={d.calvings.monthly} xKey="month" xFormat={fmtMonth} series={[{ key: "calvings", label: t("Отёлов") }, { key: "complicated", label: t("С осложнениями"), color: "var(--chart-3)" }]} height={240} />
            </Section>
            <div className="space-y-4">
              <Section title={t("Ход отёла")}>
                <BarList items={d.calvings.course.map((c) => ({ label: c.label, value: c.count }))} />
              </Section>
              <Section title={t("Приплод")}>
                <BarList items={d.calvings.calf_sex.map((c) => ({ label: t("{label} (живых {alive})", { label: c.label, alive: c.alive }), value: c.count }))} color="var(--chart-2)" />
              </Section>
            </div>
          </div>
        ) : tab === "milk" ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={t("Средний удой по месяцам")} sub={t("кг на контрольную дойку")}>
              <TrendChart data={d.productivity.monthly} dataKey="avg_milk" label={t("Удой")} unit={t("кг")} height={220} />
            </Section>
            <Section title={t("Лактационная кривая")} sub={t("Средний удой по дням лактации (интервалы 30 дней), кг")}>
              <TrendChart data={d.productivity.lactation_curve.map((x) => ({ ...x, d: `${x.dim}–${x.dim + 29}` }))} xKey="d" dataKey="avg_milk" label={t("Удой")} unit={t("кг")} height={220} area={false} />
            </Section>
            <Section title={t("Удой по номеру лактации")} sub={t("кг на контрольную дойку")}>
              <Bars data={d.productivity.by_lactation.map((x) => ({ ...x, l: t("{lactation}-я", { lactation: x.lactation }) }))} xKey="l" series={[{ key: "avg_milk", label: t("Удой") }]} unit={t("кг")} height={200} />
            </Section>
            <Section title={t("СОМК по месяцам")} sub={t("Средний уровень, тыс./мл")}>
              <TrendChart data={d.productivity.monthly} dataKey="avg_scc" label={t("СОМК")} unit={t("тыс./мл")} digits={0} height={200} area={false} reference={{ y: 200, label: "200" }} />
            </Section>
          </div>
        ) : tab === "vet" && d.veterinary ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={t("Случаи по категориям")} sub={t("Записи ветжурнала")}>
              <BarList items={d.veterinary.by_category.map((c) => ({ label: c.label, value: c.count }))} color="var(--chart-3)" />
            </Section>
            <Section title={t("Частые диагнозы")}>
              <BarList items={d.veterinary.top_diagnoses.map((c) => ({ label: c.diagnosis, value: c.count }))} color="var(--chart-3)" />
            </Section>
            <Section title={t("Обращения по месяцам")} className="lg:col-span-2">
              <Bars data={d.veterinary.monthly} xKey="month" xFormat={fmtMonth} series={[{ key: "count", label: t("Записей"), color: "var(--chart-3)" }]} height={200} />
            </Section>
          </div>
        ) : tab === "departures" ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={t("Выбытие по годам")}>
              <Bars
                data={d.departures.by_year.map((x) => ({ ...x, year: String(x.year) }))}
                xKey="year"
                stacked
                series={[
                  { key: "sold", label: t("Продажа") },
                  { key: "culled", label: t("Выбраковка") },
                  { key: "dead", label: t("Падёж"), color: "var(--crit)" },
                ]}
                height={240}
              />
            </Section>
            <Section title={t("Причины выбраковки и падежа")}>
              <BarList items={d.departures.reasons.map((r) => ({ label: r.reason, value: r.count }))} color="var(--chart-3)" />
            </Section>
          </div>
        ) : tab === "screening" ? (
          <Screening />
        ) : null}
        {d && tab !== "screening" && (
          <ul className="mt-4 space-y-1 text-[12px] text-ink-3">
            {d.notes.map((n) => (
              <li key={n} className="flex gap-1.5">
                <Info size={13} className="mt-0.5 shrink-0" /> {n}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

type Screen = {
  version: string;
  performed_at: string;
  as_of: string | null;
  window: string;
  analysed: number;
  counts: Record<string, number>;
  disclaimer: string;
  rules: { code: string; points: number; label: string; why: string }[];
  items: {
    animal_id: number;
    score: number;
    level: "high" | "medium" | "low";
    contributions: { code: string; label: string; points: number; evidence: string }[];
    last_test: { date: string; milk_kg: number; scc_thousand: number; dim: number; lactation: number };
    history_used: number;
    animal: { id: number; name: string | null; inventory_number: string; group: string | null } | null;
  }[];
};

function Screening() {
  const { t } = useI18n();
  const [level, setLevel] = useState<"medium" | "high">("medium");
  const { data, error, reload } = useApi<Screen>(`/api/herd/screening?level=${level}`, { keepPrevious: true });
  const [openRow, setOpenRow] = useState<number | null>(null);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-[400px]" />;
  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_360px]">
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line p-4">
          <div>
            <h3 className="section-title">{t("Скрининг здоровья вымени и продуктивности")}</h3>
            <p className="text-[12.5px] text-ink-3">
              {t("Проанализировано {analysed} коров · {window} · расчёт {performed_at}", { analysed: data.analysed, window: data.window, performed_at: fmtDateTime(data.performed_at) })}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Seg value={level} onChange={setLevel} options={[{ value: "medium", label: t("Средний+ ({v})", { v: (data.counts.high || 0) + (data.counts.medium || 0) }) }, { value: "high", label: t("Высокий ({v})", { v: data.counts.high || 0 }) }]} />
            <button className="btn btn-secondary btn-sm" onClick={() => download("/api/reports/screening", "screening.pdf")}>
              <FileDown size={14} /> PDF
            </button>
          </div>
        </div>
        <ul className="divide-y divide-line">
          {data.items.slice(0, 80).map((i) => (
            <li key={i.animal_id}>
              <button className="flex w-full items-center gap-4 px-4 py-3 text-left hover:bg-hover" onClick={() => setOpenRow(openRow === i.animal_id ? null : i.animal_id)} aria-expanded={openRow === i.animal_id}>
                <span className={cx("tnum flex size-10 shrink-0 items-center justify-center rounded-xl text-[14px] font-semibold", i.level === "high" ? "bg-crit-soft text-crit" : "bg-warn-soft text-warn")}>{i.score}</span>
                <span className="min-w-0 flex-1">
                  <span className="block text-[13.5px] font-medium">
                    № {i.animal?.inventory_number} · {i.animal?.name || t("без клички")} <span className="font-normal text-ink-3">· {i.animal?.group}</span>
                  </span>
                  <span className="block truncate text-[12px] text-ink-2">{i.contributions.map((c) => c.label.split(" (")[0]).join(" · ")}</span>
                </span>
                <span className="tnum hidden text-right text-[12px] text-ink-3 sm:block">
                  {t("СОМК {scc_thousand} · {milk_kg} кг", { scc_thousand: fmtNum(i.last_test.scc_thousand), milk_kg: fmtNum(i.last_test.milk_kg, 1) })}
                  <br />
                  {fmtDate(i.last_test.date)}
                </span>
              </button>
              {openRow === i.animal_id && (
                <div className="anim-fade bg-surface-2 px-4 pb-4 pl-[72px]">
                  <div className="eyebrow pt-3 pb-2">{t("Почему животное отмечено")}</div>
                  <ul className="space-y-1.5">
                    {i.contributions.map((c) => (
                      <li key={c.code} className="flex items-start gap-3 text-[13px]">
                        <span className="tnum w-9 shrink-0 font-semibold text-ink">+{c.points}</span>
                        <span>
                          <span className="font-medium">{c.label}</span>
                          <span className="block text-[12.5px] text-ink-2">{t("Значения: {evidence}", { evidence: c.evidence })}</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                  <div className="mt-3 flex items-center justify-between text-[12px] text-ink-3">
                    <span>
                      {t("Использовано контрольных доек текущей лактации: {history_used}; лактация", { history_used: i.history_used })}{" "}{i.last_test.lactation ?? "—"}, DIM {i.last_test.dim ?? "—"}
                    </span>
                    {i.animal && (
                      <Link href={`/animals/${i.animal.id}?tab=productivity`} className="btn btn-secondary btn-sm">
                        {t("Паспорт")}
                      </Link>
                    )}
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>
      <aside className="space-y-4">
        <div className="card card-pad">
          <Pill tone="info">{t("Правила, а не обученная модель")}</Pill>
          <p className="mt-3 text-[13px] text-ink-2">{data.disclaimer}</p>
          <p className="mt-2 text-[12.5px] text-ink-3">
            {t("В данных нет подтверждённых исходов (например, лабораторно подтверждённых маститов), поэтому обучение модели потребовало бы выдуманных меток. Вместо этого используется прозрачная балльная шкала. {version}.", { version: data.version })}
          </p>
        </div>
        <div className="card card-pad">
          <h3 className="section-title">{t("Правила и баллы")}</h3>
          <ul className="mt-3 space-y-3">
            {data.rules.map((r) => (
              <li key={r.code} className="text-[12.5px]">
                <div className="flex gap-2">
                  <span className="tnum w-8 shrink-0 font-semibold">+{r.points}</span>
                  <span className="font-medium">{r.label}</span>
                </div>
                <div className="pl-10 text-ink-3">{r.why}</div>
              </li>
            ))}
          </ul>
          <p className="mt-3 border-t border-line pt-3 text-[12px] text-ink-3">{t("Уровень: ≥ 50 — высокий, 25–49 — средний. Максимум 100.")}</p>
        </div>
      </aside>
    </div>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Inner />
    </Suspense>
  );
}
