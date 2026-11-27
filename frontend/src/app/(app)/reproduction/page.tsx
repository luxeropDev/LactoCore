"use client";

import { Suspense, useState } from "react";
import { Bars } from "@/components/charts/Charts";
import { InseminationDialog, UltrasoundDialog } from "@/components/forms/EventForms";
import { animalCol, Journal } from "@/components/journal/Journal";
import { Pill } from "@/components/ui/Badges";
import type { Col } from "@/components/ui/DataTable";
import { Stat } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtMonth, fmtNum } from "@/lib/format";
import type { Dictionaries, Insemination } from "@/lib/types";

type Summary = { year: number; as_of: string; inseminations: number; diagnosed: number; pregnant: number; conception_rate: number | null; monthly: { month: string; count: number }[]; awaiting_diagnosis: number };

function Inner() {
  const { can } = useAuth();
  const s = useApi<Summary>("/api/reproduction/summary").data;
  const dicts = useApi<Dictionaries>("/api/dictionaries").data;
  const [us, setUs] = useState<Insemination | null>(null);
  const [v, setV] = useState(0);
  const canWrite = can("reproduction:write");
  const columns: Col<Insemination>[] = [
    { id: "d", header: "Дата", meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<Insemination>(),
    { id: "b", header: "Бык", cell: ({ row: { original: r } }) => r.bull || <span className="text-ink-3">—</span> },
    { id: "n", header: "Попытка", meta: { align: "center", width: 80 }, cell: ({ row: { original: r } }) => <span className="tnum">{r.attempt_number ?? "—"}</span> },
    { id: "s", header: "Семя", cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.semen_type || "—"}</span> },
    { id: "t", header: "Осеменатор", cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.technician || "—"}</span> },
    { id: "u", header: "УЗИ", meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum text-ink-2">{fmtDate(r.ultrasound_date)}</span> },
    {
      id: "r",
      header: "Результат",
      cell: ({ row: { original: r } }) =>
        r.ultrasound_result ? (
          <Pill tone={r.ultrasound_result === "pregnant" ? "ok" : r.ultrasound_result === "open" ? "neutral" : "warn"}>{r.ultrasound_label}</Pill>
        ) : canWrite && r.animal?.status === "active" ? (
          <button className="btn btn-secondary btn-sm" onClick={() => setUs(r)}>
            Внести УЗИ
          </button>
        ) : (
          <span className="text-ink-3">не внесён</span>
        ),
    },
  ];
  return (
    <>
      <Journal<Insemination>
        key={v}
        title="Воспроизводство"
        description="Журнал осеменений и УЗИ-диагностики стельности. Быки сопоставлены со справочником по кличке и коду."
        endpoint="/api/reproduction"
        columns={columns}
        canCreate={canWrite}
        createLabel="Осеменение"
        CreateDialog={InseminationDialog}
        extraFilters={(f, set) => (
          <>
            <select className="input w-auto" value={f.bull_id || ""} onChange={(e) => set("bull_id", e.target.value)}>
              <option value="">Все быки</option>
              {dicts?.bulls.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
            <select className="input w-auto" value={f.result || ""} onChange={(e) => set("result", e.target.value)}>
              <option value="">Любой результат</option>
              <option value="pregnant">Стельная</option>
              <option value="open">Яловая</option>
              <option value="doubtful">Сомнительно</option>
              <option value="none">Не внесён</option>
            </select>
          </>
        )}
        summary={
          s && (
            <div className="mb-4 grid gap-4 lg:grid-cols-12">
              <div className="grid grid-cols-2 gap-3 lg:col-span-5">
                <Stat label={`Осеменений в ${s.year}`} value={fmtNum(s.inseminations)} />
                <Stat label="Оплодотворяемость" value={s.conception_rate != null ? `${fmtNum(s.conception_rate, 1)}%` : "—"} hint={`${s.pregnant} стельных из ${s.diagnosed} с УЗИ`} />
                <Stat label="С результатом УЗИ" value={fmtNum(s.diagnosed)} hint="основа расчёта оплодотворяемости" />
                <Stat label="Ожидают диагностики" value={fmtNum(s.awaiting_diagnosis)} hint="28–90 дней после осеменения" tone={s.awaiting_diagnosis ? "warn" : undefined} />
              </div>
              <div className="card card-pad lg:col-span-7">
                <h3 className="section-title">Осеменения по месяцам</h3>
                <p className="mb-2 text-[12.5px] text-ink-3">Последние 12 месяцев до {fmtDate(s.as_of)}</p>
                <Bars data={s.monthly} xKey="month" xFormat={fmtMonth} series={[{ key: "count", label: "Осеменений" }]} height={190} />
              </div>
            </div>
          )
        }
      />
      <UltrasoundDialog open={!!us} onClose={() => setUs(null)} inseminationId={us?.id ?? null} inseminationDate={us?.date} onSaved={() => setV((x) => x + 1)} />
    </>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Inner />
    </Suspense>
  );
}
