"use client";

import { ChevronRight, RefreshCw, Search, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Empty, ErrorState, Skeleton } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { cx, fmtDate, fmtDateTime } from "@/lib/format";
import type { Restriction } from "@/lib/types";

type Resp = { today: string; items: Restriction[]; total: number; animals: number; by_group: Record<string, number>; expired_awaiting_lift: number };

/** Farm-floor screen: who must not go to the bulk tank today. Large type, no analytics, works on a phone. */
export default function MilkToday() {
  const { data, error, loading, reload } = useApi<Resp>("/api/milk-safety/today", { keepPrevious: true });
  const [q, setQ] = useState("");
  const [group, setGroup] = useState("");
  const items = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (data?.items || []).filter(
      (r) =>
        (!group || (r.animal?.group || "Без группы") === group) &&
        (!s || (r.animal?.inventory_number || "").toLowerCase().includes(s) || (r.animal?.name || "").toLowerCase().includes(s) || r.medication.toLowerCase().includes(s)),
    );
  }, [data, q, group]);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="anim-fade-up mx-auto max-w-2xl">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h1 className="page-title">Ограничения на молоко сегодня</h1>
          <p className="mt-1 text-[13.5px] text-ink-2">
            Молоко этих животных не направлять в общий танк. {data && <>На {fmtDate(data.today)}.</>}
          </p>
        </div>
        <button className="btn btn-secondary btn-icon shrink-0" onClick={reload} aria-label="Обновить" disabled={loading}>
          <RefreshCw size={16} className={loading ? "animate-spin" : ""} />
        </button>
      </div>
      <div className={cx("mb-4 rounded-2xl px-5 py-4", data?.total ? "bg-crit-soft text-crit" : "bg-ok-soft text-ok")}>
        <div className="tnum text-[40px] leading-none font-semibold">{data ? data.animals : "—"}</div>
        <div className="mt-1 text-[14px] font-medium">
          {data?.total ? "животных под ограничением" : "ограничений нет"}
          {data?.expired_awaiting_lift ? ` · ${data.expired_awaiting_lift} — срок истёк, ждут снятия ветврачом` : ""}
        </div>
      </div>
      <div className="mb-3 flex gap-2">
        <label className="relative flex-1">
          <Search size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
          <input className="input h-11 pl-9 text-[15px]" inputMode="search" placeholder="Инв. №, кличка, препарат" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Поиск" />
        </label>
        {data && Object.keys(data.by_group).length > 1 && (
          <select className="input h-11 w-auto text-[15px]" value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Группа">
            <option value="">Все группы</option>
            {Object.entries(data.by_group).map(([g, n]) => (
              <option key={g} value={g}>
                {g} ({n})
              </option>
            ))}
          </select>
        )}
      </div>
      {!data ? (
        <Skeleton className="h-64" />
      ) : items.length === 0 ? (
        <div className="card">
          <Empty icon={<ShieldCheck size={20} />} title={data.total ? "Ничего не найдено" : "Все животные допущены к общему сбору"} text={data.total ? "Измените поиск или группу." : "По данным учёта действующих ограничений нет."} />
        </div>
      ) : (
        <ul className="space-y-2.5">
          {items.map((r) => {
            const expired = r.effective_status === "expired";
            return (
              <li key={r.id}>
                <Link href={r.animal ? `/animals/${r.animal.id}` : "#"} className={cx("card flex items-center gap-4 px-4 py-3.5 active:scale-[0.995]", expired ? "border-warn/40" : "border-crit/30")}>
                  <ShieldAlert size={22} className={expired ? "shrink-0 text-warn" : "shrink-0 text-crit"} />
                  <div className="min-w-0 flex-1">
                    <div className="tnum text-[22px] leading-tight font-semibold">№ {r.animal?.inventory_number || "—"}</div>
                    <div className="truncate text-[13.5px] text-ink-2">
                      {r.animal?.name || "без клички"} · {r.animal?.group || "без группы"}
                    </div>
                    <div className="mt-1 text-[13px]">
                      <span className="font-medium">{r.medication}</span>
                      <span className="text-ink-2">
                        {" "}
                        · с {fmtDate(r.start_date)} {r.end_date ? `до ${fmtDate(r.end_date)}` : "· срок не подтверждён"}
                      </span>
                    </div>
                    <div className={cx("mt-0.5 text-[12.5px] font-medium", expired ? "text-warn" : "text-crit")}>
                      {expired ? "Срок истёк — не сдавать до снятия ветврачом" : r.days_left != null ? `Осталось ${r.days_left} дн.` : "До решения ветврача"}
                    </div>
                    <div className="text-[11.5px] text-ink-3">Установил: {r.created_by} · {fmtDateTime(r.created_at)}</div>
                  </div>
                  <ChevronRight size={18} className="shrink-0 text-ink-3" />
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
