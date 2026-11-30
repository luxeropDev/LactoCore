"use client";

import { Download, Plus, Search, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { type Col, DataTable } from "@/components/ui/DataTable";
import { PageHeader, Pagination } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import type { AnimalBrief, Dictionaries, Page } from "@/lib/types";
import Link from "next/link";
import { ResolutionPill } from "@/components/ui/Badges";
import { useI18n, t, tData } from "@/i18n";

export type JournalFilters = Record<string, string>;

/** Shared layout for operational journals: filter bar, server-side table, pagination, create action. */
export function Journal<T extends { id: number }>({
  title,
  description,
  endpoint,
  columns,
  extraFilters,
  createLabel,
  canCreate,
  CreateDialog,
  summary,
  defaultFilters = {},
  onExport,
  withGroup = true,
}: {
  title: string;
  description?: React.ReactNode;
  endpoint: string;
  columns: Col<T>[];
  extraFilters?: (f: JournalFilters, set: (k: string, v: string) => void) => React.ReactNode;
  createLabel?: string;
  canCreate?: boolean;
  CreateDialog?: React.ComponentType<{ open: boolean; onClose: () => void; onSaved?: () => void }>;
  summary?: React.ReactNode;
  defaultFilters?: JournalFilters;
  onExport?: (f: JournalFilters) => void;
  withGroup?: boolean;
}) {
  const { t } = useI18n();
  const sp = useSearchParams();
  const router = useRouter();
  const [f, setF] = useState<JournalFilters>({ ...defaultFilters, ...Object.fromEntries([...sp.entries()].filter(([k]) => k !== "new")) });
  const [q, setQ] = useState(f.q || "");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(sp.get("new") === "1");
  const dicts = useApi<Dictionaries>(withGroup ? "/api/dictionaries" : null);
  useEffect(() => {
    const t = setTimeout(() => setF((x) => (x.q === q ? x : { ...x, q })), 250);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    setPage(1);
  }, [f]);
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  const params = new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][]);
  params.set("page", String(page));
  params.set("page_size", "25");
  const { data, loading, error, reload } = useApi<Page<T> & Record<string, unknown>>(`${endpoint}?${params}`, { keepPrevious: true });
  return (
    <div className="anim-fade-up">
      <PageHeader
        title={title}
        description={description}
        actions={
          <>
            {onExport && (
              <button className="btn btn-secondary" onClick={() => onExport(f)}>
                <Download size={15} />{" "}{t("Экспорт")}
              </button>
            )}
            {canCreate && CreateDialog && (
              <button className="btn btn-primary" onClick={() => setOpen(true)}>
                <Plus size={15} /> {createLabel}
              </button>
            )}
          </>
        }
      />
      {summary}
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative min-w-[220px] flex-1">
            <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
            <input className="input pl-9" placeholder={t("Инв. №, ИНЖ или кличка")} value={q} onChange={(e) => setQ(e.target.value)} />
            {q && (
              <button className="absolute top-1/2 right-2.5 -translate-y-1/2 text-ink-3" onClick={() => setQ("")} aria-label={t("Очистить")}>
                <X size={14} />
              </button>
            )}
          </div>
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-3">
            {t("с")}
            <input type="date" className="input w-[150px]" value={f.date_from || ""} onChange={(e) => set("date_from", e.target.value)} />
          </label>
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-3">
            {t("по")}
            <input type="date" className="input w-[150px]" value={f.date_to || ""} onChange={(e) => set("date_to", e.target.value)} />
          </label>
          {withGroup && (
            <select className="input w-auto" value={f.group_id || ""} onChange={(e) => set("group_id", e.target.value)} aria-label={t("Текущая группа животного")}>
              <option value="">{t("Все группы")}</option>
              {dicts.data?.groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {tData(g.name)}
                </option>
              ))}
            </select>
          )}
          {extraFilters?.(f, set)}
          {Object.values(f).some(Boolean) && (
            <button
              className="btn btn-ghost btn-sm"
              onClick={() => {
                setF({});
                setQ("");
              }}
            >
              {t("Сбросить")}
            </button>
          )}
        </div>
        <DataTable
          columns={columns}
          data={data?.items}
          loading={loading}
          error={error}
          retry={reload}
          minWidth={900}
          footer={data && <Pagination page={page} pageSize={25} total={data.total} onPage={setPage} />}
        />
      </div>
      {CreateDialog && (
        <CreateDialog
          open={open}
          onClose={() => {
            setOpen(false);
            if (sp.get("new")) router.replace(window.location.pathname);
          }}
          onSaved={reload}
        />
      )}
    </div>
  );
}

/** Reusable column: animal link with resolution status for unlinked historical records. */
export function animalCol<T extends { animal?: AnimalBrief | null; resolution?: { status: string; note: string | null; inventory_raw: string | null } }>(): Col<T> {
  return {
    id: "animal",
    header: t("Животное"),
    cell: ({ row: { original: r } }) =>
      r.animal ? (
        <Link href={`/animals/${r.animal.id}`} className="group block min-w-0" onClick={(e) => e.stopPropagation()}>
          <span className="tnum font-semibold group-hover:text-accent">№ {r.animal.inventory_number}</span>
          <span className="text-ink-2"> · {r.animal.name || t("без клички")}</span>
          {r.resolution && r.resolution.status !== "resolved" && r.resolution.status !== "manual" && (
            <span className="ml-2">
              <ResolutionPill status={r.resolution.status} note={r.resolution.note} />
            </span>
          )}
        </Link>
      ) : (
        <span className="flex items-center gap-2">
          <span className="tnum text-ink-2">{t("инв. «")}{r.resolution?.inventory_raw || "—"}»</span>
          {r.resolution && <ResolutionPill status={r.resolution.status} note={r.resolution.note} />}
        </span>
      ),
  };
}
