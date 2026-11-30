"use client";

import { Suspense } from "react";
import { DepartureDialog } from "@/components/forms/EventForms";
import { animalCol, Journal } from "@/components/journal/Journal";
import { Pill } from "@/components/ui/Badges";
import type { Col } from "@/components/ui/DataTable";
import { Stat } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtNum } from "@/lib/format";
import type { Departure } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

function Inner() {
  const { t } = useI18n();
  const { can } = useAuth();
  const counts = useApi<{ by_type: Record<string, number> }>("/api/departures?page_size=1").data?.by_type;
  const columns: Col<Departure>[] = [
    { id: "d", header: t("Дата"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<Departure>(),
    { id: "t", header: t("Вид"), cell: ({ row: { original: r } }) => <Pill tone={r.type === "dead" ? "crit" : r.type === "culled" ? "warn" : "info"}>{tData(r.type_label) || "—"}</Pill> },
    { id: "r", header: t("Причина"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.reason || "—"}</span> },
    { id: "s", header: t("Покупатель / место"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.destination || "—"}</span> },
    { id: "w", header: t("Масса, кг"), meta: { align: "right" }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtNum(r.weight_kg)}</span> },
  ];
  return (
    <Journal<Departure>
      title={t("Выбытие")}
      description={t("Продажа, выбраковка и падёж. При регистрации выбытия статус животного обновляется синхронно; противоречия статусов из исходных данных выносятся в центр контроля данных, а не исправляются молча.")}
      endpoint="/api/departures"
      columns={columns}
      withGroup={false}
      canCreate={can("departures:write")}
      createLabel={t("Выбытие")}
      CreateDialog={DepartureDialog}
      extraFilters={(f, set) => (
        <select className="input w-auto" value={f.type || ""} onChange={(e) => set("type", e.target.value)}>
          <option value="">{t("Все виды")}</option>
          <option value="sold">{t("Продажа")}</option>
          <option value="culled">{t("Выбраковка")}</option>
          <option value="dead">{t("Падёж")}</option>
        </select>
      )}
      summary={
        counts && (
          <div className="mb-4 grid grid-cols-3 gap-3">
            <Stat label={t("Продажа")} value={fmtNum(counts.sold || 0)} />
            <Stat label={t("Выбраковка")} value={fmtNum(counts.culled || 0)} />
            <Stat label={t("Падёж")} value={fmtNum(counts.dead || 0)} />
          </div>
        )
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
