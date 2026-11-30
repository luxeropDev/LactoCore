"use client";

import Link from "next/link";
import { Suspense } from "react";
import { VetEventDialog } from "@/components/forms/EventForms";
import { Journal } from "@/components/journal/Journal";
import { Pill } from "@/components/ui/Badges";
import type { Col } from "@/components/ui/DataTable";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import type { VetEvent } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

function Inner() {
  const { t } = useI18n();
  const { can } = useAuth();
  const columns: Col<VetEvent>[] = [
    { id: "d", header: t("Дата"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    { id: "t", header: t("Вид"), cell: ({ row: { original: r } }) => <Pill tone={r.type === "vaccination" ? "accent" : r.type === "test" ? "info" : "neutral"}>{tData(r.type_label)}</Pill> },
    { id: "n", header: t("Мероприятие"), cell: ({ row: { original: r } }) => <span className="font-medium">{r.title}</span> },
    { id: "p", header: t("Препарат"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.product || "—"}</span> },
    {
      id: "s",
      header: t("Охват"),
      cell: ({ row: { original: r } }) =>
        r.scope === "group" ? (
          <span>
            {t("Группа «{group}»", { group: r.group })}{" "}<span className="tnum text-ink-3">· {r.animals_count ?? "?"}{" "}{t("гол.")}</span>
          </span>
        ) : r.scope === "animal" && r.animal ? (
          <Link className="hover:text-accent" href={`/animals/${r.animal.id}`}>
            № {r.animal.inventory_number} · {r.animal.name || t("без клички")}
          </Link>
        ) : (
          <span className="text-ink-2">{t("Всё стадо")}</span>
        ),
    },
    { id: "r", header: t("Ответственный"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.responsible || "—"}</span> },
  ];
  return (
    <Journal<VetEvent>
      title={t("Ветеринарные мероприятия")}
      description={t("Вакцинации, плановые исследования, осмотры и массовые обработки — для групп и отдельных животных. Групповые мероприятия отображаются в паспорте каждого животного, находившегося в группе на дату мероприятия.")}
      endpoint="/api/veterinary-events"
      columns={columns}
      canCreate={can("vet_events:write")}
      createLabel={t("Мероприятие")}
      CreateDialog={VetEventDialog}
      extraFilters={(f, set) => (
        <select className="input w-auto" value={f.event_type || ""} onChange={(e) => set("event_type", e.target.value)}>
          <option value="">{t("Все виды")}</option>
          <option value="vaccination">{t("Вакцинация")}</option>
          <option value="test">{t("Исследование")}</option>
          <option value="exam">{t("Осмотр")}</option>
          <option value="treatment">{t("Обработка")}</option>
        </select>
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
