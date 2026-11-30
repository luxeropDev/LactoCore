"use client";

import { Suspense } from "react";
import { CalvingDialog } from "@/components/forms/EventForms";
import { animalCol, Journal } from "@/components/journal/Journal";
import { Pill } from "@/components/ui/Badges";
import type { Col } from "@/components/ui/DataTable";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import type { Calving } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

function Inner() {
  const { t } = useI18n();
  const { can } = useAuth();
  const columns: Col<Calving>[] = [
    { id: "d", header: t("Дата"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<Calving>(),
    { id: "l", header: t("Лактация"), meta: { align: "center", width: 90 }, cell: ({ row: { original: r } }) => <span className="tnum">{r.lactation_number ?? "—"}</span> },
    {
      id: "c",
      header: t("Ход отёла"),
      cell: ({ row: { original: r } }) => <Pill tone={r.course === "difficult" || r.course === "caesarean" ? "warn" : r.course ? "ok" : "neutral"}>{tData(r.course_label) || t("не указан")}</Pill>,
    },
    {
      id: "k",
      header: t("Приплод"),
      cell: ({ row: { original: r } }) => (
        <div className="flex flex-wrap items-center gap-1.5">
          {r.calf_count > 1 && <Pill tone="info">{t("Двойня")}</Pill>}
          {r.calves.map((c) => (
            <span key={c.id} className="text-[12.5px] text-ink-2">
              {c.sex === "M" ? t("бычок") : c.sex === "F" ? t("тёлочка") : "?"}
              {c.weight_kg ? t(" {weight_kg} кг", { weight_kg: c.weight_kg }) : ""}
              {c.is_alive === false ? <span className="text-crit">{" "}{t("(мёртв.)")}</span> : ""}
              {c.inventory_number ? ` · №${c.inventory_number}` : ""}
            </span>
          ))}
        </div>
      ),
    },
    { id: "x", header: t("Осложнения / примечание"), cell: ({ row: { original: r } }) => <span className={r.complications ? "text-warn" : "text-ink-3"}>{r.complications || r.notes || "—"}</span> },
  ];
  return (
    <Journal<Calving>
      title={t("Отёлы")}
      description={t("Отёлы, номера лактаций и приплод. Двойни объединены в одно событие; записи без живого телёнка или без инв. № телёнка сохраняются.")}
      endpoint="/api/calvings"
      columns={columns}
      canCreate={can("calvings:write")}
      createLabel={t("Отёл")}
      CreateDialog={CalvingDialog}
      extraFilters={(f, set) => (
        <>
          <button className={`btn btn-sm ${f.complications ? "btn-primary" : "btn-secondary"}`} onClick={() => set("complications", f.complications ? "" : "true")}>
            {t("С осложнениями")}
          </button>
          <button className={`btn btn-sm ${f.twins ? "btn-primary" : "btn-secondary"}`} onClick={() => set("twins", f.twins ? "" : "true")}>
            {t("Двойни")}
          </button>
        </>
      )}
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
