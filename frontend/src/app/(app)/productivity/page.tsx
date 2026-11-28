"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import { TrendChart } from "@/components/charts/Charts";
import { MilkDialog } from "@/components/forms/EventForms";
import { animalCol, Journal } from "@/components/journal/Journal";
import { Pill } from "@/components/ui/Badges";
import type { Col } from "@/components/ui/DataTable";
import { Seg, Skeleton } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtNum } from "@/lib/format";
import type { Milk } from "@/lib/types";

type Monthly = { month: string; avg_milk: number; avg_fat: number; avg_protein: number; avg_scc: number; tests: number; cows: number; share_scc_over_200: number }[];

function Inner() {
  const { can } = useAuth();
  const [months, setMonths] = useState("24");
  const s = useApi<{ monthly: Monthly; as_of: string }>(`/api/productivity/summary?months=${months}`, { keepPrevious: true }).data;
  const columns: Col<Milk>[] = [
    { id: "d", header: "Дата", meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<Milk>(),
    { id: "l", header: "Лакт. / DIM", cell: ({ row: { original: r } }) => <span className="tnum text-ink-2">{r.lactation_number ?? "—"} / {r.days_in_milk ?? "—"}</span> },
    { id: "m", header: "Удой, кг", meta: { align: "right" }, cell: ({ row: { original: r } }) => <span className={cx("tnum font-medium", !r.is_valid && "text-crit")}>{fmtNum(r.milk_kg, 1)}</span> },
    { id: "f", header: "Жир, %", meta: { align: "right" }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtNum(r.fat_pct, 2)}</span> },
    { id: "p", header: "Белок, %", meta: { align: "right" }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtNum(r.protein_pct, 2)}</span> },
    {
      id: "s",
      header: "СОМК, тыс./мл",
      meta: { align: "right" },
      cell: ({ row: { original: r } }) => <span className={cx("tnum", (r.scc_thousand || 0) > 400 ? "font-semibold text-crit" : (r.scc_thousand || 0) > 200 && "text-warn")}>{fmtNum(r.scc_thousand)}</span>,
    },
    {
      id: "v",
      header: "",
      cell: ({ row: { original: r } }) => (
        <div className="flex gap-1">
          {r.under_restriction && (
            <Pill tone="warn" title="На дату дойки действовало ограничение ветврача: молоко не направлялось в общий сбор">
              ограничение
            </Pill>
          )}
          {!r.is_valid ? (
            <Pill tone="crit">вне диапазона</Pill>
          ) : r.lactation_number_raw && r.lactation_number_raw !== r.lactation_number ? (
            <Pill tone="info" title={`В источнике: ${r.lactation_number_raw}`}>
              лактация?
            </Pill>
          ) : null}
        </div>
      ),
    },
  ];
  const last = s?.monthly[s.monthly.length - 1];
  return (
    <Journal<Milk>
      title="Продуктивность"
      description="Контрольные дойки: удой, жир, белок и соматические клетки в контексте лактации (номер и дни лактации рассчитаны по отёлам)."
      endpoint="/api/productivity"
      columns={columns}
      canCreate={can("productivity:write")}
      createLabel="Контрольная дойка"
      CreateDialog={MilkDialog}
      onExport={can("reports:read") ? () => download("/api/reports/productivity", "productivity.xlsx", { fmt: "xlsx", months: Number(months) || 120 }) : undefined}
      extraFilters={(f, set) => (
        <>
          <select className="input w-auto" value={f.scc_over || ""} onChange={(e) => set("scc_over", e.target.value)}>
            <option value="">СОМК: любой</option>
            <option value="200">СОМК &gt; 200</option>
            <option value="400">СОМК &gt; 400</option>
          </select>
          <button className={`btn btn-sm ${f.invalid ? "btn-primary" : "btn-secondary"}`} onClick={() => set("invalid", f.invalid ? "" : "true")}>
            Недопустимые значения
          </button>
        </>
      )}
      summary={
        <div className="mb-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-[13px] text-ink-2">
              {last ? (
                <>
                  Последний месяц ({last.month}): ср. удой <b className="tnum text-ink">{fmtNum(last.avg_milk, 1)} кг</b> · {last.cows} коров · СОМК &gt; 200 у{" "}
                  <b className="tnum text-ink">{fmtNum(last.share_scc_over_200, 1)}%</b> проб
                </>
              ) : (
                "…"
              )}
            </div>
            <div className="flex items-center gap-2">
              <Link href="/analytics?tab=screening" className="btn btn-secondary btn-sm">
                Скрининг вымени
              </Link>
              <Seg value={months} onChange={setMonths} options={[{ value: "12", label: "12 мес" }, { value: "24", label: "24 мес" }, { value: "0", label: "Всё" }]} />
            </div>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {[
              { key: "avg_milk", label: "Средний удой", unit: "кг", d: 1 },
              { key: "avg_fat", label: "Жир", unit: "%", d: 2 },
              { key: "avg_protein", label: "Белок", unit: "%", d: 2 },
              { key: "avg_scc", label: "СОМК", unit: "тыс./мл", d: 0 },
            ].map((m) => (
              <div key={m.key} className="card card-pad">
                <div className="flex items-baseline justify-between">
                  <h3 className="section-title">{m.label}</h3>
                  <span className="text-[11.5px] text-ink-3">{m.unit}</span>
                </div>
                {s ? <TrendChart data={s.monthly} dataKey={m.key} label={m.label} unit={m.unit} digits={m.d} height={150} area={m.key === "avg_milk"} /> : <Skeleton className="mt-2 h-[150px]" />}
              </div>
            ))}
          </div>
        </div>
      }
    />
  );
}

export default function Page() {
  return (
    <Suspense>
      <Inner />
    </Suspense>
  );
}
