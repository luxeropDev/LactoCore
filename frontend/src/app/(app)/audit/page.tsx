"use client";

import { useState } from "react";
import { type Col, DataTable } from "@/components/ui/DataTable";
import { PageHeader, Pagination } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { fmtDateTime } from "@/lib/format";
import { useI18n } from "@/i18n";

type Row = { id: number; at: string; user: string; action: string; entity_type: string | null; entity_id: string | null; meta: Record<string, unknown> | null; ip: string | null };


export default function AuditPage() {
  const { t } = useI18n();
  const cols: Col<Row>[] = [
    { id: "at", header: t("Время"), meta: { width: 160 }, cell: ({ row: { original: r } }) => <span className="tnum">{fmtDateTime(r.at)}</span> },
    { id: "u", header: t("Пользователь"), cell: ({ row: { original: r } }) => <span className="font-medium">{r.user}</span> },
    { id: "a", header: t("Действие"), cell: ({ row: { original: r } }) => <span className="font-mono text-[12.5px]">{r.action}</span> },
    { id: "e", header: t("Объект"), cell: ({ row: { original: r } }) => <span className="text-ink-2">{r.entity_type ? `${r.entity_type}${r.entity_id ? ` #${r.entity_id}` : ""}` : "—"}</span> },
    { id: "m", header: t("Детали"), cell: ({ row: { original: r } }) => <span className="line-clamp-1 max-w-[420px] font-mono text-[11.5px] text-ink-3" title={JSON.stringify(r.meta)}>{r.meta ? JSON.stringify(r.meta) : "—"}</span> },
    { id: "ip", header: "IP", cell: ({ row: { original: r } }) => <span className="tnum text-[12px] text-ink-3">{r.ip || "—"}</span> },
  ];
  const [f, setF] = useState({ user: "", action: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const params = new URLSearchParams({ page: String(page), page_size: "50", ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)) });
  const { data, loading, error, reload } = useApi<{ total: number; items: Row[]; actions: string[] }>(`/api/audit?${params}`, { keepPrevious: true });
  const set = (k: string, v: string) => {
    setF({ ...f, [k]: v });
    setPage(1);
  };
  return (
    <div className="anim-fade-up">
      <PageHeader title={t("Журнал аудита")} description={t("Входы, изменения данных, импорт, выгрузки и решения по качеству данных. Доступен руководителю. Журнал не редактируется из интерфейса.")} />
      <div className="card overflow-hidden">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <select className="input w-auto" value={f.user} onChange={(e) => set("user", e.target.value)}>
            <option value="">{t("Все пользователи")}</option>
            {["zootech", "vet", "operator", "manager", "system"].map((u) => (
              <option key={u}>{u}</option>
            ))}
          </select>
          <select className="input w-auto" value={f.action} onChange={(e) => set("action", e.target.value)}>
            <option value="">{t("Все действия")}</option>
            {data?.actions.map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
          <input type="date" className="input w-[150px]" value={f.date_from} onChange={(e) => set("date_from", e.target.value)} />
          <input type="date" className="input w-[150px]" value={f.date_to} onChange={(e) => set("date_to", e.target.value)} />
        </div>
        <DataTable columns={cols} data={data?.items} loading={loading} error={error} retry={reload} dense footer={data && <Pagination page={page} pageSize={50} total={data.total} onPage={setPage} />} />
      </div>
    </div>
  );
}
