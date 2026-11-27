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

const CATS = [
  ["mastitis", "Мастит"],
  ["reproductive", "Репродуктивные"],
  ["hoof", "Конечности/копыта"],
  ["metabolic", "Обмен веществ"],
  ["respiratory", "Респираторные"],
  ["digestive", "ЖКТ"],
  ["injury", "Травмы"],
  ["other", "Прочее"],
];

function Inner() {
  const { can } = useAuth();
  const [restr, setRestr] = useState<VetRecord | null>(null);
  const columns: Col<VetRecord>[] = [
    { id: "d", header: "Дата", meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<VetRecord>(),
    {
      id: "dx",
      header: "Диагноз",
      cell: ({ row: { original: r } }) => (
        <div>
          <div className="font-medium">{r.diagnosis || <span className="text-warn">не указан</span>}</div>
          <div className="text-[11.5px] text-ink-3">{r.category_label}</div>
        </div>
      ),
    },
    { id: "t", header: "Лечение", cell: ({ row: { original: r } }) => <span className="line-clamp-2 max-w-[240px] text-ink-2">{r.treatment || "—"}</span> },
    { id: "m", header: "Препарат", cell: ({ row: { original: r } }) => (r.medication ? <span>{r.medication}</span> : r.treatment ? <Pill tone="warn">не указан</Pill> : <span className="text-ink-3">—</span>) },
    { id: "c", header: "Курс", cell: ({ row: { original: r } }) => <span className="tnum text-ink-2">{r.duration_days ? `${r.duration_days} дн.` : "—"}</span> },
    { id: "v", header: "Ветврач", cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.veterinarian || "—"}</span> },
    { id: "o", header: "Исход", cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.outcome || "—"}</span> },
    {
      id: "a",
      header: "",
      meta: { width: 44 },
      cell: ({ row: { original: r } }) =>
        can("restrictions:write") && r.medication && r.animal?.status === "active" ? (
          <button className="btn btn-ghost btn-sm btn-icon" title="Установить ограничение на молоко" onClick={() => setRestr(r)}>
            <ShieldAlert size={15} />
          </button>
        ) : null,
    },
  ];
  return (
    <>
      <Journal<VetRecord>
        title="Ветеринарный журнал"
        description="Заболевания, диагнозы и лечение. Редактирование диагнозов и назначений доступно только ветврачу."
        endpoint="/api/veterinary"
        columns={columns}
        canCreate={can("veterinary:write")}
        createLabel="Ветзапись"
        CreateDialog={VetDialog}
        extraFilters={(f, set) => (
          <>
            <select className="input w-auto" value={f.category || ""} onChange={(e) => set("category", e.target.value)}>
              <option value="">Все категории</option>
              {CATS.map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
            <button className={`btn btn-sm ${f.incomplete ? "btn-primary" : "btn-secondary"}`} onClick={() => set("incomplete", f.incomplete ? "" : "true")}>
              Неполные записи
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
