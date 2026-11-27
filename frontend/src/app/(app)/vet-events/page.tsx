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

function Inner() {
  const { can } = useAuth();
  const columns: Col<VetEvent>[] = [
    { id: "d", header: "Дата", meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    { id: "t", header: "Вид", cell: ({ row: { original: r } }) => <Pill tone={r.type === "vaccination" ? "accent" : r.type === "test" ? "info" : "neutral"}>{r.type_label}</Pill> },
    { id: "n", header: "Мероприятие", cell: ({ row: { original: r } }) => <span className="font-medium">{r.title}</span> },
    { id: "p", header: "Препарат", cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.product || "—"}</span> },
    {
      id: "s",
      header: "Охват",
      cell: ({ row: { original: r } }) =>
        r.scope === "group" ? (
          <span>
            Группа «{r.group}» <span className="tnum text-ink-3">· {r.animals_count ?? "?"} гол.</span>
          </span>
        ) : r.scope === "animal" && r.animal ? (
          <Link className="hover:text-accent" href={`/animals/${r.animal.id}`}>
            № {r.animal.inventory_number} · {r.animal.name || "без клички"}
          </Link>
        ) : (
          <span className="text-ink-2">Всё стадо</span>
        ),
    },
    { id: "r", header: "Ответственный", cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.responsible || "—"}</span> },
  ];
  return (
    <Journal<VetEvent>
      title="Ветеринарные мероприятия"
      description="Вакцинации, плановые исследования, осмотры и массовые обработки — для групп и отдельных животных. Групповые мероприятия отображаются в паспорте каждого животного, находившегося в группе на дату мероприятия."
      endpoint="/api/veterinary-events"
      columns={columns}
      canCreate={can("vet_events:write")}
      createLabel="Мероприятие"
      CreateDialog={VetEventDialog}
      extraFilters={(f, set) => (
        <select className="input w-auto" value={f.event_type || ""} onChange={(e) => set("event_type", e.target.value)}>
          <option value="">Все виды</option>
          <option value="vaccination">Вакцинация</option>
          <option value="test">Исследование</option>
          <option value="exam">Осмотр</option>
          <option value="treatment">Обработка</option>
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
