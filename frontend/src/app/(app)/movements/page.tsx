"use client";

import { ArrowRight } from "lucide-react";
import { Suspense } from "react";
import { MovementDialog } from "@/components/forms/EventForms";
import { animalCol, Journal } from "@/components/journal/Journal";
import type { Col } from "@/components/ui/DataTable";
import { useApi } from "@/hooks/useApi";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import type { Dictionaries, Movement } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

function Inner() {
  const { t } = useI18n();
  const { can } = useAuth();
  const dicts = useApi<Dictionaries>("/api/dictionaries").data;
  const columns: Col<Movement>[] = [
    { id: "d", header: t("Дата"), meta: { width: 104 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDate(r.date)}</span> },
    animalCol<Movement>(),
    {
      id: "g",
      header: t("Перевод"),
      cell: ({ row: { original: r } }) => (
        <span className="inline-flex items-center gap-2">
          <span className="text-ink-2">{r.from_group || "—"}</span>
          <ArrowRight size={13} className="text-ink-3" />
          <span className="font-medium">{r.to_group || "—"}</span>
        </span>
      ),
    },
    { id: "r", header: t("Причина"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.reason || "—"}</span> },
    { id: "p", header: t("Ответственный"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.responsible || "—"}</span> },
  ];
  return (
    <Journal<Movement>
      title={t("Перемещения")}
      description={t("Переводы между технологическими группами. Названия групп нормализованы («Дойн.1», «Дойная гр. 1» → «Дойное 1»), исходные значения сохранены.")}
      endpoint="/api/movements"
      columns={columns}
      canCreate={can("movements:write")}
      createLabel={t("Перевод")}
      CreateDialog={MovementDialog}
      extraFilters={(f, set) => (
        <select className="input w-auto" value={f.to_group_id || ""} onChange={(e) => set("to_group_id", e.target.value)}>
          <option value="">{t("В любую группу")}</option>
          {dicts?.groups.map((g) => (
            <option key={g.id} value={g.id}>
              → {tData(g.name)}
            </option>
          ))}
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
