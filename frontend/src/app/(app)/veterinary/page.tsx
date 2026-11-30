"use client";

import { ShieldAlert } from "lucide-react";
import { Suspense, useState } from "react";
import { RestrictionDialog, VetDialog } from "@/components/forms/EventForms";
import { animalCol, Journal } from "@/components/journal/Journal";
import { Pill } from "@/components/ui/Badges";
import type { Col } from "@/components/ui/DataTable";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import type { VetRecord } from "@/lib/types";
import { useI18n, msg, tData } from "@/i18n";

const CATS = [
  ["mastitis", msg("Мастит")],
  ["reproductive", msg("Репродуктивные")],
  ["hoof", msg("Конечности/копыта")],
  ["metabolic", msg("Обмен веществ")],
  ["respiratory", msg("Респираторные")],
  ["digestive", msg("ЖКТ")],
  ["injury", msg("Травмы")],
  ["other", msg("Прочее")],
];

function Inner() {
  const { t } = useI18n();
  const { can } = useAuth();
  const [restr, setRestr] = useState<VetRecord | null>(null);
  const columns: Col<VetRecord>[] = [
    { id: "d", header: t("Дата"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<VetRecord>(),
    {
      id: "dx",
      header: t("Диагноз"),
      cell: ({ row: { original: r } }) => (
        <div>
          <div className="font-medium">{r.diagnosis || <span className="text-warn">{t("не указан")}</span>}</div>
          <div className="text-[11.5px] text-ink-3">{tData(r.category_label)}</div>
        </div>
      ),
    },
    { id: "t", header: t("Лечение"), cell: ({ row: { original: r } }) => <span className="line-clamp-2 max-w-[240px] text-ink-2">{r.treatment || "—"}</span> },
    { id: "m", header: t("Препарат"), cell: ({ row: { original: r } }) => (r.medication ? <span>{r.medication}</span> : r.treatment ? <Pill tone="warn">{t("не указан")}</Pill> : <span className="text-ink-3">—</span>) },
    { id: "c", header: t("Курс"), cell: ({ row: { original: r } }) => <span className="tnum text-ink-2">{r.duration_days ? t("{duration_days} дн.", { duration_days: r.duration_days }) : "—"}</span> },
    { id: "v", header: t("Ветврач"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.veterinarian || "—"}</span> },
    { id: "o", header: t("Исход"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.outcome || "—"}</span> },
    {
      id: "a",
      header: "",
      meta: { width: 44 },
      cell: ({ row: { original: r } }) =>
        can("restrictions:write") && r.medication && r.animal?.status === "active" ? (
          <button className="btn btn-ghost btn-sm btn-icon" title={t("Установить ограничение на молоко")} onClick={() => setRestr(r)}>
            <ShieldAlert size={15} />
          </button>
        ) : null,
    },
  ];
  return (
    <>
      <Journal<VetRecord>
        title={t("Ветеринарный журнал")}
        description={t("Заболевания, диагнозы и лечение. Редактирование диагнозов и назначений доступно только ветврачу.")}
        endpoint="/api/veterinary"
        columns={columns}
        canCreate={can("veterinary:write")}
        createLabel={t("Ветзапись")}
        CreateDialog={VetDialog}
        extraFilters={(f, set) => (
          <>
            <select className="input w-auto" value={f.category || ""} onChange={(e) => set("category", e.target.value)}>
              <option value="">{t("Все категории")}</option>
              {CATS.map(([k, l]) => (
                <option key={k} value={k}>
                  {t(l)}
                </option>
              ))}
            </select>
            <button className={`btn btn-sm ${f.incomplete ? "btn-primary" : "btn-secondary"}`} onClick={() => set("incomplete", f.incomplete ? "" : "true")}>
              {t("Неполные записи")}
            </button>
          </>
        )}
      />
      <RestrictionDialog
        open={!!restr}
        onClose={() => setRestr(null)}
        animal={restr?.animal}
        vetRecord={restr ? { id: restr.id, medication: restr.medication, date: restr.date } : null}
      />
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
