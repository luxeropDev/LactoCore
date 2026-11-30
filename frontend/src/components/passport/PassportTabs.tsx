"use client";

import {
  ArrowLeftRight,
  ArrowRight,
  Baby,
  Check,
  Copy,
  Dna,
  ExternalLink,
  FileDown,
  HeartPulse,
  Lock,
  LogOut,
  Milk as MilkIcon,
  Plus,
  ShieldAlert,
  Sprout,
  Syringe,
  Truck,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Spark, TrendChart } from "@/components/charts/Charts";
import { RestrictionDialog, UltrasoundDialog } from "@/components/forms/EventForms";
import { Pill, SeverityDot, SeverityPill } from "@/components/ui/Badges";
import { DataTable, type Col } from "@/components/ui/DataTable";
import { Empty, ErrorState, Seg, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtNum } from "@/lib/format";
import type { Calving, Departure, Insemination, Milk, Movement, Restriction, TimelineEvent, VetEvent, VetRecord } from "@/lib/types";
import type { Passport } from "./types";
import { useI18n, tData } from "@/i18n";

function Card({ title, action, children, className }: { title: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={cx("card", className)}>
      <div className="flex items-center justify-between px-5 pt-4 pb-2">
        <h3 className="section-title">{title}</h3>
        {action}
      </div>
      <div className="px-5 pb-5">{children}</div>
    </section>
  );
}

const EVENT_ICON: Record<string, React.ElementType> = {
  birth: Sprout,
  arrival: Truck,
  insemination: Dna,
  ultrasound: Dna,
  calving: Baby,
  milk: MilkIcon,
  disease: HeartPulse,
  vaccination: Syringe,
  vet_event: Syringe,
  restriction: ShieldAlert,
  movement: ArrowLeftRight,
  departure: LogOut,
};
const CAT_TONE: Record<string, string> = {
  lifecycle: "bg-sunken text-ink-2",
  reproduction: "bg-accent-soft text-accent-soft-ink",
  productivity: "bg-info-soft text-info",
  veterinary: "bg-crit-soft text-crit",
  movement: "bg-warn-soft text-warn",
};

function TimelineList({ items, compact }: { items: TimelineEvent[]; compact?: boolean }) {
  const { t } = useI18n();
  return (
    <ol className="relative">
      {items.map((e, i) => {
        const Icon = EVENT_ICON[e.type] || ArrowRight;
        return (
          <li key={i} className="relative flex gap-3.5 pb-4 last:pb-0">
            {i < items.length - 1 && <span className="absolute top-8 bottom-0 left-[15px] w-px bg-line" />}
            <span className={cx("relative z-[1] flex size-8 shrink-0 items-center justify-center rounded-full", CAT_TONE[e.category])}>
              <Icon size={15} />
            </span>
            <div className="min-w-0 flex-1 pt-1">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="text-[13.5px] font-medium">{e.title}</span>
                <span className="tnum text-[12px] text-ink-3">{fmtDate(e.date)}</span>
                {e.meta?.valid === false && <Pill tone="warn">{t("недопустимое значение")}</Pill>}
                {Boolean(e.meta?.complications) && <Pill tone="warn">{t("осложнения")}</Pill>}
              </div>
              {e.description && <div className={cx("text-[12.5px] text-ink-2", compact && "truncate")}>{e.description}</div>}
              {!compact && e.source?.sheet && (
                <div className="mt-0.5 text-[11px] text-ink-3">
                  {t("Источник: лист «{sheet}», строка {row}", { sheet: e.source.sheet, row: e.source.row })}
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

// =========================================================================== overview
export function OverviewTab({ p, onTab }: { p: Passport; onTab: (t: "history" | "reproduction" | "calvings" | "productivity" | "health") => void }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const milk = [...p.latest_milk].reverse();
  return (
    <div className="grid gap-4 xl:grid-cols-12">
      <div className="space-y-4 xl:col-span-8">
        <div className="grid gap-4 md:grid-cols-2">
          {p.sex !== "M" && (
            <Card title={t("Воспроизводство")} action={can("reproduction:read") && <button className="btn btn-ghost btn-sm" onClick={() => onTab("reproduction")}>{t("Подробнее")}</button>}>
              <div className="text-[20px] font-semibold tracking-tight">{p.reproductive_state?.label}</div>
              <div className="mt-0.5 text-[13px] text-ink-2">{p.reproductive_state?.detail || t("по данным учёта")}</div>
              {p.recent_inseminations.length > 0 && (
                <ul className="mt-4 space-y-1.5 border-t border-line pt-3 text-[12.5px]">
                  {p.recent_inseminations.map((i) => (
                    <li key={i.id} className="flex justify-between gap-3">
                      <span className="tnum text-ink-3">{fmtDate(i.date)}</span>
                      <span className="truncate text-ink-2">{i.bull}</span>
                      <span className="shrink-0">{tData(i.ultrasound_label) || "—"}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
          {p.sex !== "M" && (
            <Card title={t("Последний отёл")} action={can("calvings:read") && <button className="btn btn-ghost btn-sm" onClick={() => onTab("calvings")}>{t("Все")}</button>}>
              {p.latest_calving ? (
                <>
                  <div className="flex items-baseline gap-2">
                    <span className="tnum text-[20px] font-semibold">{fmtDate(p.latest_calving.date)}</span>
                    <span className="text-[13px] text-ink-2">{t("лактация")}{" "}{p.latest_calving.lactation_number ?? "—"}</span>
                  </div>
                  <div className="mt-1 text-[13px] text-ink-2">
                    {tData(p.latest_calving.course_label) || t("Ход не указан")}
                    {p.latest_calving.calf_count > 1 && t(" · двойня")}
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {p.latest_calving.calves.map((c) => (
                      <Pill key={c.id} tone={c.is_alive === false ? "crit" : "neutral"}>
                        {c.sex === "M" ? t("Бычок") : c.sex === "F" ? t("Тёлочка") : t("Пол не указан")}
                        {c.weight_kg ? t(" · {weight_kg} кг", { weight_kg: c.weight_kg }) : ""}
                        {c.is_alive === false ? t(" · мёртв.") : ""}
                      </Pill>
                    ))}
                  </div>
                  {p.latest_calving.complications && <div className="mt-3 rounded-lg bg-warn-soft px-2.5 py-1.5 text-[12.5px] text-warn">{t("Осложнения: {complications}", { complications: p.latest_calving.complications })}</div>}
                </>
              ) : (
                <div className="text-[13px] text-ink-3">{t("Отёлы не зарегистрированы")}</div>
              )}
            </Card>
          )}
          {can("productivity:read") && p.sex !== "M" && (
            <Card title={t("Контрольные дойки")} action={<button className="btn btn-ghost btn-sm" onClick={() => onTab("productivity")}>{t("График")}</button>}>
              {milk.length ? (
                <>
                  <div className="grid grid-cols-4 gap-2">
                    {[
                      [t("Удой"), milk[milk.length - 1].milk_kg, t("кг"), 1],
                      [t("Жир"), milk[milk.length - 1].fat_pct, "%", 2],
                      [t("Белок"), milk[milk.length - 1].protein_pct, "%", 2],
                      [t("СОМК"), milk[milk.length - 1].scc_thousand, t("тыс."), 0],
                    ].map(([l, v, u, d]) => (
                      <div key={l as string}>
                        <div className="text-[11.5px] text-ink-3">{l}</div>
                        <div className={cx("tnum text-[16px] font-semibold", l === t("СОМК") && (v as number) > 200 && "text-warn")}>
                          {fmtNum(v as number, d as number)} <span className="text-[11px] font-normal text-ink-3">{u}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-2 text-[12px] text-ink-3">{t("Последняя: {date} · DIM", { date: fmtDate(milk[milk.length - 1].date) })}{" "}{milk[milk.length - 1].days_in_milk ?? "—"}</div>
                  {milk.length > 1 && <Spark data={milk} dataKey="milk_kg" />}
                </>
              ) : (
                <div className="text-[13px] text-ink-3">{t("Нет контрольных доек")}</div>
              )}
            </Card>
          )}
          <Card title={t("Ветеринария")} action={<button className="btn btn-ghost btn-sm" onClick={() => onTab("health")}>{t("Здоровье")}</button>}>
            {p.latest_vet.length ? (
              <ul className="space-y-2.5">
                {p.latest_vet.map((v) => (
                  <li key={v.id} className="text-[13px]">
                    <div className="flex justify-between gap-2">
                      <span className="font-medium">{v.diagnosis || t("Без диагноза")}</span>
                      <span className="tnum text-ink-3">{fmtDate(v.date)}</span>
                    </div>
                    {v.medication !== undefined && <div className="truncate text-[12.5px] text-ink-2">{v.medication || t("препарат не указан")}{v.outcome ? ` · ${v.outcome}` : ""}</div>}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="text-[13px] text-ink-3">{t("Ветеринарных записей нет")}</div>
            )}
          </Card>
        </div>
        <Card title={t("Последние события")} action={<button className="btn btn-ghost btn-sm" onClick={() => onTab("history")}>{t("Вся история")}</button>}>
          {p.recent_events.length ? <TimelineList items={p.recent_events} compact /> : <div className="text-[13px] text-ink-3">{t("Событий нет")}</div>}
        </Card>
      </div>
      <div className="space-y-4 xl:col-span-4">
        <Card title={t("Замечания по данным")} action={can("quality:read") && p.alerts.length > 0 && <Link href={`/quality?animal_id=${p.id}`} className="btn btn-ghost btn-sm">{t("Открыть")}</Link>}>
          {p.alerts.length === 0 ? (
            <div className="flex items-center gap-2 text-[13px] text-ok">
              <Check size={15} />{" "}{t("Противоречий не обнаружено")}
            </div>
          ) : (
            <ul className="space-y-3">
              {p.alerts.map((a) => (
                <li key={a.id} className="text-[13px]">
                  <div className="flex items-center gap-2 font-medium">
                    <SeverityDot severity={a.severity} /> {a.title}
                  </div>
                  <div className="mt-0.5 line-clamp-3 text-[12.5px] text-ink-2">{a.description}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={t("Сведения реестра")}>
          <dl className="space-y-2.5 text-[13px]">
            {[
              [t("Мать"), p.mother ? <Link className="text-accent hover:underline" href={`/animals/${p.mother.id}`}>{p.mother.name || "—"} · № {p.mother.inventory_number}</Link> : p.mother_ref_raw ? t("инв. № {mother_ref_raw} (не сопоставлена)", { mother_ref_raw: p.mother_ref_raw }) : "—"],
              [t("Отец"), p.father?.name || p.father_ref_raw || "—"],
              [t("Страна"), p.origin_country || "—"],
              [t("Иностранный №"), p.foreign_id || "—"],
              [t("Поступление"), fmtDate(p.arrival_date)],
              [t("Потомство в реестре"), p.offspring_count],
              [t("Примечание"), p.notes || "—"],
            ].map(([k, v]) => (
              <div key={k as string} className="flex justify-between gap-4">
                <dt className="shrink-0 text-ink-3">{k}</dt>
                <dd className="text-right">{v}</dd>
              </div>
            ))}
          </dl>
        </Card>
      </div>
    </div>
  );
}

// =========================================================================== history
export function HistoryTab({ id }: { id: string }) {
  const { t } = useI18n();
  const [cat, setCat] = useState("all");
  const [limit, setLimit] = useState(60);
  const { data, error, reload } = useApi<{ items: TimelineEvent[] }>(`/api/animals/${id}/timeline`);
  const items = useMemo(() => (data?.items || []).filter((e) => cat === "all" || e.category === cat), [data, cat]);
  const byYear = useMemo(() => {
    const m = new Map<string, TimelineEvent[]>();
    items.slice(0, limit).forEach((e) => {
      const y = e.date?.slice(0, 4) || t("Без даты");
      m.set(y, [...(m.get(y) || []), e]);
    });
    return [...m.entries()];
  }, [items, limit, t]);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="card card-pad">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <Seg
          value={cat}
          onChange={(v) => {
            setCat(v);
            setLimit(60);
          }}
          options={[
            { value: "all", label: t("Все") },
            { value: "reproduction", label: t("Воспроизводство") },
            { value: "veterinary", label: t("Ветеринария") },
            { value: "productivity", label: t("Продуктивность") },
            { value: "movement", label: t("Перемещения") },
            { value: "lifecycle", label: t("Жизненный цикл") },
          ]}
        />
        <span className="text-[12.5px] text-ink-3">{t("{length} событий · единая хронология из всех журналов", { length: items.length })}</span>
      </div>
      {!data ? (
        <Skeleton className="h-[400px]" />
      ) : items.length === 0 ? (
        <Empty title={t("Событий нет")} text={t("В выбранной категории записей не найдено.")} />
      ) : (
        <div className="space-y-6">
          {byYear.map(([year, evs]) => (
            <div key={year} className="grid gap-4 md:grid-cols-[72px_1fr]">
              <div className="tnum text-[15px] font-semibold text-ink-3 md:sticky md:top-20 md:self-start">{year}</div>
              <TimelineList items={evs} />
            </div>
          ))}
          {items.length > limit && (
            <button className="btn btn-secondary w-full" onClick={() => setLimit((l) => l + 100)}>
              {t("Показать ещё ({n})", { n: items.length - limit })}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// =========================================================================== reproduction
export function ReproductionTab({ id, canWrite, onAdd, onChanged }: { id: string; canWrite: boolean; onAdd: () => void; onChanged: () => void }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<{ state: { label: string; detail: string | null }; inseminations: Insemination[] }>(`/api/animals/${id}/reproduction`);
  const [us, setUs] = useState<Insemination | null>(null);
  const cols: Col<Insemination>[] = [
    { id: "d", header: t("Дата"), cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    { id: "n", header: t("Попытка"), meta: { align: "center" }, cell: ({ row: { original: r } }) => <span className="tnum">{r.attempt_number ?? "—"}</span> },
    { id: "b", header: t("Бык"), cell: ({ row: { original: r } }) => r.bull || <span className="text-ink-3">—</span> },
    { id: "s", header: t("Семя"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.semen_type || "—"}</span> },
    { id: "t", header: t("Осеменатор"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.technician || "—"}</span> },
    { id: "h", header: t("Выявление охоты"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.heat_detection || "—"}</span> },
    { id: "u", header: t("УЗИ"), cell: ({ row: { original: r } }) => <span className="tnum text-ink-2">{fmtDate(r.ultrasound_date)}</span> },
    {
      id: "r",
      header: t("Результат"),
      cell: ({ row: { original: r } }) =>
        r.ultrasound_result ? (
          <Pill tone={r.ultrasound_result === "pregnant" ? "ok" : r.ultrasound_result === "open" ? "neutral" : "warn"}>{tData(r.ultrasound_label)}</Pill>
        ) : canWrite ? (
          <button className="btn btn-secondary btn-sm" onClick={() => setUs(r)}>
            {t("Внести УЗИ")}
          </button>
        ) : (
          <span className="text-ink-3">{t("не внесён")}</span>
        ),
    },
  ];
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="space-y-4">
      <div className="card card-pad flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="eyebrow">{t("Текущее состояние (по данным учёта)")}</div>
          <div className="mt-1 text-[20px] font-semibold">{data?.state.label || "…"}</div>
          {data?.state.detail && <div className="text-[13px] text-ink-2">{data.state.detail}</div>}
        </div>
        {canWrite && (
          <button className="btn btn-primary" onClick={onAdd}>
            <Plus size={15} />{" "}{t("Осеменение")}
          </button>
        )}
      </div>
      <div className="card overflow-hidden">
        <DataTable columns={cols} data={data?.inseminations} loading={!data} empty={<Empty title={t("Осеменений нет")} />} />
      </div>
      <UltrasoundDialog
        open={!!us}
        onClose={() => setUs(null)}
        inseminationId={us?.id ?? null}
        inseminationDate={us?.date}
        onSaved={() => {
          reload();
          onChanged();
        }}
      />
    </div>
  );
}

// =========================================================================== calvings
export function CalvingsTab({ id, canWrite, onAdd }: { id: string; canWrite: boolean; onAdd: () => void }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<{ items: Calving[] }>(`/api/animals/${id}/calvings`);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="space-y-3">
      {canWrite && (
        <div className="flex justify-end">
          <button className="btn btn-primary" onClick={onAdd}>
            <Plus size={15} />{" "}{t("Отёл")}
          </button>
        </div>
      )}
      {!data ? (
        <Skeleton className="h-40" />
      ) : data.items.length === 0 ? (
        <div className="card">
          <Empty title={t("Отёлов нет")} text={t("Для этого животного отёлы не зарегистрированы.")} />
        </div>
      ) : (
        data.items.map((c) => (
          <div key={c.id} className="card card-pad grid gap-4 md:grid-cols-[180px_1fr_auto]">
            <div>
              <div className="tnum text-[18px] font-semibold">{fmtDate(c.date)}</div>
              <div className="text-[13px] text-ink-2">{t("Лактация")}{" "}{c.lactation_number ?? "—"}</div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <Pill tone={c.has_complications ? "warn" : "ok"}>{tData(c.course_label) || t("Ход не указан")}</Pill>
                {c.calf_count > 1 && <Pill tone="info">{t("Двойня")}</Pill>}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {c.calves.map((x) => (
                <div key={x.id} className="min-w-[150px] rounded-xl border border-line px-3 py-2.5">
                  <div className="text-[13.5px] font-medium">{x.sex === "M" ? t("Бычок") : x.sex === "F" ? t("Тёлочка") : t("Пол не указан")}</div>
                  <div className="text-[12.5px] text-ink-2">
                    {x.weight_kg ? t("{weight_kg} кг", { weight_kg: x.weight_kg }) : t("вес не указан")} · {x.is_alive === false ? <span className="text-crit">{t("мёртворождённый")}</span> : t("живой")}
                  </div>
                  {x.inventory_number && (
                    <div className="mt-1 text-[12.5px]">
                      {x.calf_animal_id ? (
                        <Link href={`/animals/${x.calf_animal_id}`} className="text-accent hover:underline">
                          {t("инв. № {inventory_number} →", { inventory_number: x.inventory_number })}
                        </Link>
                      ) : (
                        <span className="text-ink-3">{t("инв. № {inventory_number} (нет в реестре)", { inventory_number: x.inventory_number })}</span>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="max-w-[260px] text-[12.5px] text-ink-2">
              {c.complications && <div className="text-warn">{t("Осложнения: {complications}", { complications: c.complications })}</div>}
              {c.notes && c.notes !== c.complications && <div>{c.notes}</div>}
              {c.source.sheet && <div className="mt-1 text-[11px] text-ink-3">{t("Лист «{sheet}», стр. {row}", { sheet: c.source.sheet, row: c.source.row })}</div>}
            </div>
          </div>
        ))
      )}
    </div>
  );
}

// =========================================================================== productivity
type Prod = {
  measurements: Milk[];
  lactations: { lactation: number | string; tests: number; avg_milk: number | null; peak_milk: number | null; avg_fat: number | null; avg_protein: number | null; avg_scc: number | null; first: string; last: string }[];
  note: string;
};
export function ProductivityTab({ id, canWrite, onAdd }: { id: string; canWrite: boolean; onAdd: () => void }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<Prod>(`/api/animals/${id}/productivity`);
  const [lact, setLact] = useState<string>("all");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-[400px]" />;
  const rows = data.measurements.filter((m) => lact === "all" || String(m.lactation_number ?? "—") === lact);
  const valid = rows.filter((m) => m.is_valid).map((m) => ({ ...m, x: fmtDate(m.date, { short: true }) }));
  const invalid = rows.filter((m) => !m.is_valid);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Seg
          value={lact}
          onChange={setLact}
          options={[{ value: "all", label: t("Все лактации") }, ...data.lactations.map((l) => ({ value: String(l.lactation), label: l.lactation === "—" ? t("Без отёла") : t("Лактация {lactation}", { lactation: l.lactation }) }))]}
        />
        {canWrite && (
          <button className="btn btn-primary" onClick={onAdd}>
            <Plus size={15} />{" "}{t("Контрольная дойка")}
          </button>
        )}
      </div>
      {valid.length === 0 ? (
        <div className="card">
          <Empty title={t("Нет контрольных доек")} />
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {[
            { key: "milk_kg", label: t("Удой"), unit: t("кг"), d: 1 },
            { key: "scc_thousand", label: t("СОМК"), unit: t("тыс./мл"), d: 0, ref: { y: 200, label: "200" } },
            { key: "fat_pct", label: t("Жир"), unit: "%", d: 2 },
            { key: "protein_pct", label: t("Белок"), unit: "%", d: 2 },
          ].map((m) => (
            <div key={m.key} className="card card-pad">
              <div className="mb-2 flex items-baseline justify-between">
                <h3 className="section-title">{m.label}</h3>
                <span className="text-[12px] text-ink-3">{t("{unit}, по датам контрольных доек", { unit: m.unit })}</span>
              </div>
              <TrendChart data={valid} dataKey={m.key} xKey="x" label={m.label} unit={m.unit} digits={m.d} height={180} area={m.key === "milk_kg"} reference={m.ref} />
            </div>
          ))}
        </div>
      )}
      <p className="text-[12.5px] text-ink-3">{data.note}</p>
      <div className="card overflow-hidden">
        <table className="table">
          <thead>
            <tr>
              <th>{t("Лактация")}</th>
              <th style={{ textAlign: "right" }}>{t("Доек")}</th>
              <th style={{ textAlign: "right" }}>{t("Ср. удой, кг")}</th>
              <th style={{ textAlign: "right" }}>{t("Пик, кг")}</th>
              <th style={{ textAlign: "right" }}>{t("Жир, %")}</th>
              <th style={{ textAlign: "right" }}>{t("Белок, %")}</th>
              <th style={{ textAlign: "right" }}>{t("СОМК")}</th>
              <th>{t("Период")}</th>
            </tr>
          </thead>
          <tbody className="tnum">
            {data.lactations.map((l) => (
              <tr key={String(l.lactation)}>
                <td>{l.lactation === "—" ? t("Без привязки к отёлу") : l.lactation}</td>
                <td align="right">{l.tests}</td>
                <td align="right">{fmtNum(l.avg_milk, 1)}</td>
                <td align="right">{fmtNum(l.peak_milk, 1)}</td>
                <td align="right">{fmtNum(l.avg_fat, 2)}</td>
                <td align="right">{fmtNum(l.avg_protein, 2)}</td>
                <td align="right">{fmtNum(l.avg_scc)}</td>
                <td className="text-ink-2">
                  {fmtDate(l.first)} – {fmtDate(l.last)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {invalid.length > 0 && (
        <div className="card card-pad">
          <h3 className="section-title text-warn">{t("Исключённые значения ({length})", { length: invalid.length })}</h3>
          <ul className="mt-2 space-y-1 text-[13px] text-ink-2">
            {invalid.map((m) => (
              <li key={m.id} className="tnum">
                {t("{date}: удой", { date: fmtDate(m.date) })}{" "}{m.milk_kg ?? "—"}{" "}{t("кг, жир")}{" "}{m.fat_pct ?? "—"}{t("%, белок")}{" "}{m.protein_pct ?? "—"}{t("% — вне допустимого диапазона (лист «{sheet}», стр. {row})", { sheet: m.source.sheet, row: m.source.row })}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// =========================================================================== health
type Health = { access: "full" | "limited"; records: VetRecord[]; records_count: number; events: VetEvent[]; restrictions: Restriction[] };
export function HealthTab({ p, onChanged }: { p: Passport; onChanged: () => void }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const { data, error, reload } = useApi<Health>(`/api/animals/${p.id}/health`);
  const [restr, setRestr] = useState<VetRecord | null | undefined>(undefined);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-[300px]" />;
  const canRestrict = can("restrictions:write") && p.status === "active";
  return (
    <div className="space-y-4">
      <Card
        title={t("Ограничения на молоко")}
        action={
          canRestrict && (
            <button className="btn btn-secondary btn-sm" onClick={() => setRestr(null)}>
              <ShieldAlert size={14} />{" "}{t("Установить")}
            </button>
          )
        }
      >
        {data.restrictions.length === 0 ? (
          <div className="text-[13px] text-ink-3">{t("Ограничений не устанавливалось. Срок ограничения никогда не рассчитывается автоматически по диагнозу.")}</div>
        ) : (
          <ul className="divide-y divide-line">
            {data.restrictions.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-[13px]">
                <span>
                  <span className="font-medium">{r.medication}</span>
                  <span className="text-ink-2">
                    {" "}
                    · {fmtDate(r.start_date)} – {r.end_date ? fmtDate(r.end_date) : t("до снятия")} · {r.created_by}
                  </span>
                  <span className="block text-[12px] text-ink-3">{t("Основание: {basis}", { basis: r.basis })}</span>
                </span>
                <Pill tone={r.effective_status === "active" ? "warn" : r.effective_status === "expired" ? "info" : "neutral"} dot>
                  {r.effective_status === "active" ? t("Действует") : r.effective_status === "expired" ? t("Срок истёк, не закрыто") : r.status === "lifted" ? t("Снято") : t("Отменено")}
                </Pill>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title={t("Заболевания и лечение ({records_count})", { records_count: data.records_count })}>
        {data.access === "limited" ? (
          <div className="flex items-start gap-2.5 rounded-xl bg-sunken p-3.5 text-[13px] text-ink-2">
            <Lock size={15} className="mt-0.5 shrink-0" />
            {t("Диагнозы и назначения доступны ветврачу, зоотехнику и руководителю. Для вашей роли показаны только ограничения на молоко и вакцинации.")}
          </div>
        ) : data.records.length === 0 ? (
          <div className="text-[13px] text-ink-3">{t("Записей нет")}</div>
        ) : (
          <div className="-mx-5 overflow-x-auto">
            <table className="table min-w-[820px]">
              <thead>
                <tr>
                  <th>{t("Дата")}</th>
                  <th>{t("Диагноз")}</th>
                  <th>{t("Лечение")}</th>
                  <th>{t("Препарат")}</th>
                  <th>{t("Курс")}</th>
                  <th>{t("Ветврач")}</th>
                  <th>{t("Исход")}</th>
                  {canRestrict && <th />}
                </tr>
              </thead>
              <tbody>
                {data.records.map((v) => (
                  <tr key={v.id}>
                    <td className="tnum">{fmtDate(v.date)}</td>
                    <td>
                      <div className="font-medium">{v.diagnosis || <span className="text-warn">{t("не указан")}</span>}</div>
                      <div className="text-[11.5px] text-ink-3">{tData(v.category_label)}</div>
                    </td>
                    <td className="max-w-[220px] text-ink-2">{v.treatment || "—"}</td>
                    <td>{v.medication || <span className="text-warn">{t("не указан")}</span>}</td>
                    <td className="tnum text-ink-2">{v.duration_days ? t("{duration_days} дн.", { duration_days: v.duration_days }) : "—"}</td>
                    <td className="text-ink-2">{v.veterinarian || "—"}</td>
                    <td className="text-ink-2">{v.outcome || "—"}</td>
                    {canRestrict && (
                      <td>
                        {v.medication && (
                          <button className="btn btn-ghost btn-sm" onClick={() => setRestr(v)} title={t("Установить ограничение на молоко по этой записи")}>
                            <ShieldAlert size={14} />
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Card title={t("Вакцинации и ветмероприятия")}>
        {data.events.length === 0 ? (
          <div className="text-[13px] text-ink-3">{t("Мероприятий не зарегистрировано")}</div>
        ) : (
          <ul className="divide-y divide-line">
            {data.events.map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 py-2.5 text-[13px]">
                <span className="min-w-0">
                  <span className="font-medium">{e.title}</span>
                  <span className="text-ink-2"> · {e.product || t("препарат не указан")}</span>
                  <span className="block text-[12px] text-ink-3">{e.scope === "group" ? t("Групповое мероприятие: {group}", { group: e.group }) : t("Индивидуально")} · {e.responsible || "—"}</span>
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  <Pill tone={e.type === "vaccination" ? "accent" : "neutral"}>{tData(e.type_label)}</Pill>
                  <span className="tnum text-ink-3">{fmtDate(e.date)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <RestrictionDialog
        open={restr !== undefined}
        onClose={() => setRestr(undefined)}
        animal={p}
        vetRecord={restr ? { id: restr.id, medication: restr.medication, date: restr.date } : null}
        onSaved={() => {
          reload();
          onChanged();
        }}
      />
    </div>
  );
}

// =========================================================================== movements
export function MovementsTab({ id, canWrite, onAdd }: { id: string; canWrite: boolean; onAdd: () => void }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<{ items: Movement[]; departures: Departure[] }>(`/api/animals/${id}/movements`);
  const cols: Col<Movement>[] = [
    { id: "d", header: t("Дата"), cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    { id: "f", header: t("Из группы"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.from_group || "—"}</span> },
    { id: "a", header: "", meta: { width: 30 }, cell: () => <ArrowRight size={14} className="text-ink-3" /> },
    { id: "t", header: t("В группу"), cell: ({ row: { original: r } }) => <span className="font-medium">{r.to_group || "—"}</span> },
    { id: "r", header: t("Причина"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.reason || "—"}</span> },
    { id: "p", header: t("Ответственный"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.responsible || "—"}</span> },
  ];
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="space-y-4">
      {data?.departures.map((d) => (
        <div key={d.id} className="card card-pad flex flex-wrap items-center gap-4">
          <LogOut size={18} className="text-ink-3" />
          <div className="flex-1">
            <div className="font-semibold">
              {t("Выбытие: {type_label} · {date}", { type_label: tData(d.type_label), date: fmtDate(d.date) })}
            </div>
            <div className="text-[13px] text-ink-2">
              {d.reason || "—"}
              {d.destination ? ` · ${d.destination}` : ""}
              {d.weight_kg ? t(" · {weight_kg} кг", { weight_kg: d.weight_kg }) : ""}
            </div>
          </div>
        </div>
      ))}
      <div className="card overflow-hidden">
        <div className="flex items-center justify-between px-5 pt-4 pb-2">
          <h3 className="section-title">{t("История переводов")}</h3>
          {canWrite && (
            <button className="btn btn-primary btn-sm" onClick={onAdd}>
              <Plus size={14} />{" "}{t("Перевод")}
            </button>
          )}
        </div>
        <DataTable columns={cols} data={data?.items} loading={!data} minWidth={640} empty={<Empty title={t("Переводов нет")} />} />
      </div>
    </div>
  );
}

// Genealogy lives in ./Genealogy.tsx (deeper ancestry, descendants, completeness by generation).

// =========================================================================== documents
type Docs = { origin: Record<string, string | null>; veterinary: { records: number; last: string | null; categories: string[] }; history: Record<string, number | string | null>; verify_url: string; can_view_vet: boolean };
export function DocumentsTab({ p, qr }: { p: Passport; qr: string | null }) {
  const { t } = useI18n();
  const toast = useToast();
  const { data } = useApi<Docs>(`/api/animals/${p.id}/documents`);
  const [copied, setCopied] = useState(false);
  return (
    <div className="grid gap-4 lg:grid-cols-12">
      <div className="card card-pad lg:col-span-4">
        <h3 className="section-title">{t("QR-код паспорта")}</h3>
        {/* eslint-disable-next-line @next/next/no-img-element -- QR is an in-memory blob URL from an authenticated request; next/image cannot optimise it */}
        <div className="mt-4 flex justify-center rounded-2xl border border-line bg-white p-4">{qr ? <img src={qr} alt="QR" className="size-48" /> : <div className="skeleton size-48" />}</div>
        <p className="mt-3 text-[12.5px] text-ink-2">{t("Ведёт на публичную страницу проверки с ограниченными данными (маскированный ИНЖ, порода, год рождения, статус). Ветеринарные сведения и сотрудники не раскрываются.")}</p>
        <div className="mt-3 flex gap-2">
          <button
            className="btn btn-secondary btn-sm flex-1"
            onClick={() => {
              navigator.clipboard?.writeText(p.verify_url);
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}{" "}{t("Ссылка")}
          </button>
          <a className="btn btn-secondary btn-sm flex-1" href={p.verify_url.replace(/^https?:\/\/[^/]+/, "")} target="_blank" rel="noreferrer">
            <ExternalLink size={14} />{" "}{t("Проверить")}
          </a>
        </div>
      </div>
      <div className="space-y-4 lg:col-span-8">
        <div className="card card-pad flex flex-wrap items-center justify-between gap-4">
          <div>
            <h3 className="section-title">{t("PDF-паспорт животного")}</h3>
            <p className="mt-1 max-w-md text-[12.5px] text-ink-2">
              {t("Идентификация, происхождение, родители, воспроизводство, отёлы, продуктивность, ветеринарные сведения, вакцинации, перемещения и QR-код. Разделы зависят от прав вашей роли.")}
            </p>
          </div>
          <button className="btn btn-primary" onClick={() => download(`/api/animals/${p.id}/passport.pdf`, "passport.pdf").catch((e) => toast({ kind: "error", title: t("Ошибка"), text: e.message }))}>
            <FileDown size={15} />{" "}{t("Скачать PDF")}
          </button>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          <Card title={t("Происхождение")}>
            <div className="space-y-1 text-[13px] text-ink-2">
              <div>{data?.origin.type || "—"}</div>
              <div>{data?.origin.country || t("страна не указана")}</div>
              {data?.origin.foreign_id && <div className="font-mono text-[12px]">{data.origin.foreign_id}</div>}
              {data?.origin.arrival_date && <div>{t("поступление {arrival_date}", { arrival_date: fmtDate(data.origin.arrival_date) })}</div>}
            </div>
          </Card>
          <Card title={t("Ветеринарная сводка")}>
            <div className="text-[13px] text-ink-2">
              <div>
                {t("Записей:")}{" "}<span className="tnum font-medium text-ink">{data?.veterinary.records ?? "—"}</span>
              </div>
              <div>{t("Последняя: {last}", { last: fmtDate(data?.veterinary.last) })}</div>
              {data?.can_view_vet && data.veterinary.categories.length > 0 && <div className="mt-1">{data.veterinary.categories.join(", ")}</div>}
            </div>
          </Card>
          <Card title={t("Историческая сводка")}>
            <div className="tnum space-y-0.5 text-[13px] text-ink-2">
              <div>{t("Осеменений:")}{" "}{data?.history.inseminations ?? "—"}</div>
              <div>{t("Отёлов:")}{" "}{data?.history.calvings ?? "—"}</div>
              <div>{t("Контрольных доек:")}{" "}{data?.history.milk_tests ?? "—"}</div>
              <div>{t("Первая запись: {v}", { v: fmtDate(data?.history.first_record as string) })}</div>
            </div>
          </Card>
        </div>
        <Card title={t("Идентификаторы и источник")}>
          <table className="table">
            <thead>
              <tr>
                <th>{t("Тип")}</th>
                <th>{t("Значение")}</th>
                <th>{t("Исходное")}</th>
                <th>{t("Период")}</th>
              </tr>
            </thead>
            <tbody>
              {p.identifiers.map((i, k) => (
                <tr key={k}>
                  <td>{{ inzh: t("ИНЖ"), inventory: t("Инв. №"), foreign: t("Иностранный") }[i.type] || i.type}</td>
                  <td className="font-mono text-[12.5px]">{i.value}</td>
                  <td className="font-mono text-[12.5px] text-ink-3">{i.raw && i.raw !== i.value ? i.raw : "—"}</td>
                  <td className="tnum text-ink-2">
                    {fmtDate(i.valid_from)} – {i.valid_to ? fmtDate(i.valid_to) : i.is_current ? t("по н.в.") : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {p.source.sheet && (
            <details className="mt-3 text-[12.5px]">
              <summary className="cursor-pointer text-ink-2">
                {t("Исходная запись: лист «{sheet}», строка {row}", { sheet: p.source.sheet, row: p.source.row })}
              </summary>
              <pre className="scroll-thin mt-2 overflow-x-auto rounded-xl bg-sunken p-3 text-[11.5px] text-ink-2">{JSON.stringify(p.source.raw, null, 2)}</pre>
            </details>
          )}
        </Card>
        {p.alerts.length > 0 && (
          <Card title={t("Открытые замечания")}>
            <ul className="space-y-1.5">
              {p.alerts.map((a) => (
                <li key={a.id} className="flex items-center gap-2 text-[13px]">
                  <SeverityPill severity={a.severity} /> {a.title}
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </div>
  );
}
