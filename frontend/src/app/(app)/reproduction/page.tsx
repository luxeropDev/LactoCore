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
import { useI18n, tData } from "@/i18n";

type Summary = { year: number; as_of: string; inseminations: number; diagnosed: number; pregnant: number; conception_rate: number | null; monthly: { month: string; count: number }[]; awaiting_diagnosis: number };

function Inner() {
  const { t } = useI18n();
  const { can } = useAuth();
  const s = useApi<Summary>("/api/reproduction/summary").data;
  const dicts = useApi<Dictionaries>("/api/dictionaries").data;
  const [us, setUs] = useState<Insemination | null>(null);
  const [v, setV] = useState(0);
  const canWrite = can("reproduction:write");
  const columns: Col<Insemination>[] = [
    { id: "d", header: t("Дата"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<Insemination>(),
    { id: "b", header: t("Бык"), cell: ({ row: { original: r } }) => r.bull || <span className="text-ink-3">—</span> },
    { id: "n", header: t("Попытка"), meta: { align: "center", width: 80 }, cell: ({ row: { original: r } }) => <span className="tnum">{r.attempt_number ?? "—"}</span> },
    { id: "s", header: t("Семя"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.semen_type || "—"}</span> },
    { id: "t", header: t("Осеменатор"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.technician || "—"}</span> },
    { id: "u", header: t("УЗИ"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum text-ink-2">{fmtDate(r.ultrasound_date)}</span> },
    {
      id: "r",
      header: t("Результат"),
      cell: ({ row: { original: r } }) =>
        r.ultrasound_result ? (
          <Pill tone={r.ultrasound_result === "pregnant" ? "ok" : r.ultrasound_result === "open" ? "neutral" : "warn"}>{tData(r.ultrasound_label)}</Pill>
        ) : canWrite && r.animal?.status === "active" ? (
          <button className="btn btn-secondary btn-sm" onClick={() => setUs(r)}>
            {t("Внести УЗИ")}
          </button>
        ) : (
          <span className="text-ink-3">{t("не внесён")}</span>
        ),
    },
  ];
  return (
    <>
      <Journal<Insemination>
        key={v}
        title={t("Воспроизводство")}
        description={t("Журнал осеменений и УЗИ-диагностики стельности. Быки сопоставлены со справочником по кличке и коду.")}
        endpoint="/api/reproduction"
        columns={columns}
        canCreate={canWrite}
        createLabel={t("Осеменение")}
        CreateDialog={InseminationDialog}
        extraFilters={(f, set) => (
          <>
            <select className="input w-auto" value={f.bull_id || ""} onChange={(e) => set("bull_id", e.target.value)}>
              <option value="">{t("Все быки")}</option>
              {dicts?.bulls.map((b) => (
                <option key={b.id} value={b.id}>
                  {tData(b.name)}
                </option>
              ))}
            </select>
            <select className="input w-auto" value={f.result || ""} onChange={(e) => set("result", e.target.value)}>
              <option value="">{t("Любой результат")}</option>
              <option value="pregnant">{t("Стельная")}</option>
              <option value="open">{t("Яловая")}</option>
              <option value="doubtful">{t("Сомнительно")}</option>
              <option value="none">{t("Не внесён")}</option>
            </select>
          </>
        )}
        summary={
          s && (
            <div className="mb-4 grid gap-4 lg:grid-cols-12">
              <div className="grid grid-cols-2 gap-3 lg:col-span-5">
                <Stat label={t("Осеменений в {year}", { year: s.year })} value={fmtNum(s.inseminations)} />
                <Stat label={t("Оплодотворяемость")} value={s.conception_rate != null ? `${fmtNum(s.conception_rate, 1)}%` : "—"} hint={t("{pregnant} стельных из {diagnosed} с УЗИ", { pregnant: s.pregnant, diagnosed: s.diagnosed })} />
                <Stat label={t("С результатом УЗИ")} value={fmtNum(s.diagnosed)} hint={t("основа расчёта оплодотворяемости")} />
                <Stat label={t("Ожидают диагностики")} value={fmtNum(s.awaiting_diagnosis)} hint={t("28–90 дней после осеменения")} tone={s.awaiting_diagnosis ? "warn" : undefined} />
              </div>
              <div className="card card-pad lg:col-span-7">
                <h3 className="section-title">{t("Осеменения по месяцам")}</h3>
                <p className="mb-2 text-[12.5px] text-ink-3">{t("Последние 12 месяцев до {as_of}", { as_of: fmtDate(s.as_of) })}</p>
                <Bars data={s.monthly} xKey="month" xFormat={fmtMonth} series={[{ key: "count", label: t("Осеменений") }]} height={190} />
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
