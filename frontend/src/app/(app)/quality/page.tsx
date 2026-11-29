"use client";

import type { RowSelectionState } from "@tanstack/react-table";
import { Download, ExternalLink, RefreshCw, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { Pill, SeverityDot, SeverityPill } from "@/components/ui/Badges";
import { type Col, DataTable, selectColumn } from "@/components/ui/DataTable";
import { IDENTITY_CODES, IDENTITY_ENTITIES, IdentityPanel } from "@/components/quality/IdentityPanel";
import { Dialog, Field } from "@/components/ui/Dialog";
import { PageHeader, Pagination, Seg } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ANOMALY_STATUS_LABEL, cx, fmtDateTime, fmtNum, SEVERITY_LABEL } from "@/lib/format";
import type { Anomaly, Page } from "@/lib/types";

type Summary = {
  by_status: Record<string, number>;
  by_severity: Record<string, number>;
  by_category: Record<string, number>;
  by_code: { code: string; title: string; category: string; severity: string; count: number }[];
  categories: Record<string, string>;
  animals_total: number;
  animals_affected: number;
  clean_share: number | null;
  last_check: string | null;
};

function Inner() {
  const sp = useSearchParams();
  const { can, user } = useAuth();
  const toast = useToast();
  const [category, setCategory] = useState(sp.get("category") || "");
  const [severity, setSeverity] = useState(sp.get("severity") || "");
  const [status, setStatus] = useState(sp.get("status") || "open,reviewed");
  const [code, setCode] = useState(sp.get("code") || "");
  const [animalId] = useState(sp.get("animal_id") || "");
  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [sort, setSort] = useState<"severity" | "detected" | "category">("severity");
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<RowSelectionState>({});
  const [open, setOpen] = useState<Anomaly | null>(null);
  const [bulk, setBulk] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setDq(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    setPage(1);
    setSel({});
  }, [category, severity, status, code, dq, sort]);
  const summary = useApi<Summary>("/api/anomalies/summary");
  const params = new URLSearchParams({ sort, page: String(page), page_size: "25", status, ...(category && { category }), ...(severity && { severity }), ...(code && { code }), ...(dq && { q: dq }), ...(animalId && { animal_id: animalId }) });
  const { data, loading, error, reload } = useApi<Page<Anomaly>>(`/api/anomalies?${params}`, { keepPrevious: true });
  const s = summary.data;
  const refreshAll = () => {
    invalidate("/api/anomalies");
    reload();
    summary.reload();
  };
  const columns = useMemo<Col<Anomaly>[]>(
    () => [
      ...(can("quality:resolve") ? [selectColumn<Anomaly>()] : []),
      { id: "sev", header: "Важность", meta: { width: 120 }, cell: ({ row: { original: a } }) => <SeverityPill severity={a.severity} /> },
      {
        id: "t",
        header: "Проблема",
        cell: ({ row: { original: a } }) => (
          <div className="max-w-[520px] py-1.5">
            <div className="font-medium">{a.title}</div>
            <div className="line-clamp-1 text-[12px] text-ink-2">{a.description}</div>
          </div>
        ),
      },
      { id: "c", header: "Категория", cell: ({ row: { original: a } }) => <span className="text-ink-2">{a.category_label}</span> },
      {
        id: "a",
        header: "Животное",
        cell: ({ row: { original: a } }) =>
          a.animal ? (
            <Link href={`/animals/${a.animal.id}`} onClick={(e) => e.stopPropagation()} className="tnum hover:text-accent">
              № {a.animal.inventory_number}
            </Link>
          ) : (
            <span className="text-ink-3">—</span>
          ),
      },
      { id: "s", header: "Источник", cell: ({ row: { original: a } }) => <span className="text-[12.5px] text-ink-3">{a.source_sheet ? `${a.source_sheet}, стр. ${a.source_row ?? "—"}` : "—"}</span> },
      {
        id: "st",
        header: "Статус",
        cell: ({ row: { original: a } }) => (
          <Pill tone={a.status === "open" ? "neutral" : a.status === "reviewed" ? "info" : a.status === "resolved" ? "ok" : "neutral"}>{ANOMALY_STATUS_LABEL[a.status]}</Pill>
        ),
      },
    ],
    [can],
  );
  const selected = Object.keys(sel).filter((k) => sel[k]);
  return (
    <div className="anim-fade-up">
      <PageHeader
        title="Контроль данных"
        description="Автоматическая проверка идентификаторов, жизненного цикла, воспроизводства, ветеринарии, продуктивности и импорта. Данные с высоким влиянием не исправляются молча — каждое замечание проверяется и закрывается с комментарием."
        actions={
          <>
            {can("export:run") && (
              <button className="btn btn-secondary" onClick={() => download("/api/anomalies/export", "data-quality.xlsx", { fmt: "xlsx", status, category, severity })}>
                <Download size={15} /> Экспорт
              </button>
            )}
            {can("quality:resolve") && (
              <button
                className="btn btn-secondary"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const r = await api<{ detected: number; new: number; obsolete: number }>("/api/anomalies/rescan", { method: "POST" });
                    toast({ kind: "success", title: "Проверка выполнена", text: `Обнаружено ${r.detected}, новых ${r.new}, больше не воспроизводится ${r.obsolete}` });
                    refreshAll();
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <RefreshCw size={15} className={busy ? "animate-spin" : ""} /> Перепроверить
              </button>
            )}
          </>
        }
      />
      <div className="mb-4 grid gap-3 md:grid-cols-2 xl:grid-cols-6">
        <div className="card card-pad xl:col-span-2">
          <div className="text-[12.5px] text-ink-2">Записи без открытых замечаний</div>
          <div className="tnum mt-2 text-[26px] leading-none font-semibold">{s?.clean_share != null ? `${fmtNum(s.clean_share, 1)}%` : "—"}</div>
          <div className="mt-2 text-[12px] text-ink-3">
            {s ? `${fmtNum(s.animals_affected)} из ${fmtNum(s.animals_total)} животных имеют замечания` : ""} · проверка {fmtDateTime(s?.last_check)}
          </div>
        </div>
        {(["critical", "high", "medium", "low"] as const).map((k) => (
          <button key={k} onClick={() => setSeverity(severity === k ? "" : k)} className={cx("card card-pad text-left transition-colors", severity === k && "ring-1 ring-line-strong bg-surface-2")}>
            <div className="flex items-center gap-2 text-[12.5px] text-ink-2">
              <SeverityDot severity={k} /> {SEVERITY_LABEL[k]}
            </div>
            <div className="tnum mt-2 text-[26px] leading-none font-semibold">{s?.by_severity[k] ?? "—"}</div>
          </button>
        ))}
      </div>
      <div className="grid gap-4 xl:grid-cols-[260px_1fr]">
        <aside className="card h-fit p-2">
          <div className="eyebrow px-2.5 pt-2 pb-1.5">Категории</div>
          <button onClick={() => { setCategory(""); setCode(""); }} className={cx("flex w-full justify-between rounded-[10px] px-2.5 py-2 text-[13px]", !category && !code ? "bg-fill-strong font-medium" : "hover:bg-fill")}>
            Все <span className="tnum text-ink-3">{Object.values(s?.by_category || {}).reduce((a, b) => a + b, 0)}</span>
          </button>
          {s &&
            Object.entries(s.categories).map(([k, l]) => (
              <button key={k} onClick={() => { setCategory(k); setCode(""); }} className={cx("flex w-full justify-between rounded-[10px] px-2.5 py-2 text-[13px]", category === k && !code ? "bg-fill-strong font-medium" : "hover:bg-fill")}>
                {l} <span className="tnum text-ink-3">{s.by_category[k] || 0}</span>
              </button>
            ))}
          <div className="eyebrow px-2.5 pt-4 pb-1.5">Типы проблем</div>
          <div className="scroll-thin max-h-[340px] overflow-y-auto">
            {s?.by_code
              .filter((c) => !category || c.category === category)
              .map((c) => (
                <button key={c.code} onClick={() => setCode(code === c.code ? "" : c.code)} className={cx("flex w-full items-center gap-2 rounded-[10px] px-2.5 py-1.5 text-left text-[12.5px]", code === c.code ? "bg-fill-strong font-medium" : "hover:bg-fill")}>
                  <SeverityDot severity={c.severity} />
                  <span className="flex-1 truncate">{c.title}</span>
                  <span className="tnum text-ink-3">{c.count}</span>
                </button>
              ))}
          </div>
        </aside>
        <div className="card min-w-0 overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 border-b border-line-soft p-3">
            <div className="relative min-w-[200px] flex-1">
              <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
              <input className="input pl-9" placeholder="Поиск по описанию, инв. №, ИНЖ" value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
            <Seg value={status} onChange={setStatus} options={[{ value: "open,reviewed", label: "К работе" }, { value: "resolved,dismissed", label: "Закрытые" }, { value: "obsolete", label: "Устаревшие" }, { value: "all", label: "Все" }]} />
            <select className="input w-auto" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} aria-label="Сортировка">
              <option value="severity">По важности</option>
              <option value="detected">По дате обнаружения</option>
              <option value="category">По категории</option>
            </select>
          </div>
          {selected.length > 0 && (
            <div className="flex items-center gap-2 border-b border-line-soft bg-fill px-4 py-2 text-[13px]">
              <span className="font-medium">Выбрано: {selected.length}</span>
              <button className="btn btn-secondary btn-sm" onClick={() => setBulk(true)}>
                Изменить статус
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => setSel({})}>
                Снять выделение
              </button>
            </div>
          )}
          <DataTable
            columns={columns}
            data={data?.items}
            loading={loading}
            error={error}
            retry={reload}
            onRowClick={setOpen}
            getRowId={(a) => String(a.id)}
            selection={sel}
            onSelectionChange={can("quality:resolve") ? setSel : undefined}
            minWidth={900}
            footer={data && <Pagination page={page} pageSize={25} total={data.total} onPage={setPage} />}
          />
        </div>
      </div>
      <AnomalyDialog a={open} onClose={() => setOpen(null)} onDone={refreshAll} canResolve={can("quality:resolve")} userName={user?.full_name} />
      <BulkDialog open={bulk} ids={selected} onClose={() => setBulk(false)} onDone={() => { setSel({}); refreshAll(); }} />
    </div>
  );
}

function AnomalyDialog({ a, onClose, onDone, canResolve, userName }: { a: Anomaly | null; onClose: () => void; onDone: () => void; canResolve: boolean; userName?: string }) {
  const toast = useToast();
  const users = useApi<{ id: number; name: string; roles: string[] }[]>(canResolve ? "/api/anomalies/users" : null).data;
  const [note, setNote] = useState("");
  const [assignee, setAssignee] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setNote(a?.resolution_note || "");
    setAssignee(a?.assigned_to_id ? String(a.assigned_to_id) : "");
    setErr(null);
  }, [a]);
  if (!a) return null;
  const save = async (status?: string) => {
    try {
      await api(`/api/anomalies/${a.id}`, { method: "PATCH", body: { ...(status && { status }), resolution_note: note || null, assigned_to_id: assignee ? Number(assignee) : null } });
      toast({ kind: "success", title: status ? `Статус: ${ANOMALY_STATUS_LABEL[status]}` : "Сохранено" });
      onClose();
      onDone();
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  const ids = (a.details?.animal_ids as number[] | undefined) || [];
  return (
    <Dialog
      open
      onClose={onClose}
      width={720}
      title={a.title}
      description={
        <span className="flex flex-wrap items-center gap-2">
          <SeverityPill severity={a.severity} /> <span>{a.category_label}</span> · <span className="font-mono text-[11.5px]">{a.code}</span>
        </span>
      }
      footer={
        canResolve && !["resolved", "dismissed"].includes(a.status) ? (
          <>
            <button className="btn btn-ghost mr-auto" onClick={() => save()}>
              Сохранить
            </button>
            <button className="btn btn-secondary" onClick={() => save("dismissed")}>
              Не является ошибкой
            </button>
            <button className="btn btn-secondary" onClick={() => save("reviewed")}>
              Проверено
            </button>
            <button className="btn btn-primary" onClick={() => save("resolved")}>
              Решено
            </button>
          </>
        ) : canResolve ? (
          <button className="btn btn-secondary" onClick={() => save("open")}>
            Открыть повторно
          </button>
        ) : undefined
      }
    >
      <div className="space-y-4 text-[13.5px]">
        <p className="leading-relaxed">{a.description}</p>
        {a.suggested_action && (
          <div className="rounded-xl bg-fill px-3.5 py-2.5 text-ink-2">
            <span className="font-semibold text-ink">Рекомендуемое действие: </span>
            {a.suggested_action}
          </div>
        )}
        <dl className="grid grid-cols-2 gap-3 text-[13px]">
          <div>
            <dt className="text-[11.5px] text-ink-3">Животное</dt>
            <dd>
              {a.animal ? (
                <Link href={`/animals/${a.animal.id}`} className="inline-flex items-center gap-1 text-accent hover:underline">
                  № {a.animal.inventory_number} · {a.animal.name || "без клички"} <ExternalLink size={12} />
                </Link>
              ) : (
                "не связано"
              )}
            </dd>
          </div>
          <div>
            <dt className="text-[11.5px] text-ink-3">Источник</dt>
            <dd>{a.source_sheet ? `лист «${a.source_sheet}», строка ${a.source_row ?? "—"}` : "—"}</dd>
          </div>
          <div>
            <dt className="text-[11.5px] text-ink-3">Обнаружено</dt>
            <dd className="tnum">{fmtDateTime(a.detected_at)}</dd>
          </div>
          <div>
            <dt className="text-[11.5px] text-ink-3">Статус</dt>
            <dd>
              {ANOMALY_STATUS_LABEL[a.status]}
              {a.resolved_by ? ` · ${a.resolved_by}, ${fmtDateTime(a.resolved_at)}` : ""}
            </dd>
          </div>
        </dl>
        {ids.length > 1 && (
          <div>
            <div className="mb-1.5 text-[11.5px] text-ink-3">Связанные записи реестра</div>
            <div className="flex flex-wrap gap-2">
              {ids.map((id) => (
                <Link key={id} href={`/animals/${id}`} className="btn btn-secondary btn-sm">
                  Животное #{id}
                </Link>
              ))}
            </div>
          </div>
        )}
        {ids.length > 1 && ["POSSIBLE_DUPLICATE", "INZH_DUPLICATE"].includes(a.code) && <MergeLink ids={ids} />}
        {a.category === "ml" && <MLDetails details={a.details} />}
        {canResolve && a.entity_type && a.entity_id && IDENTITY_ENTITIES.includes(a.entity_type) && IDENTITY_CODES.includes(a.code) && !["resolved", "dismissed"].includes(a.status) && (
          <IdentityPanel
            entityType={a.entity_type}
            entityId={a.entity_id}
            onResolved={() => {
              onClose();
              onDone();
            }}
          />
        )}
        {canResolve ? (
          <div className="grid gap-3 sm:grid-cols-[1fr_200px]">
            <Field label="Комментарий / решение" hint="Обязателен при закрытии">
              <textarea className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={`Например: сверено с биркой, ИНЖ исправлен (${userName || ""})`} />
            </Field>
            <Field label="Ответственный">
              <select className="input" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                <option value="">Не назначен</option>
                {users?.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        ) : (
          a.resolution_note && <div className="rounded-xl bg-sunken p-3 text-ink-2">{a.resolution_note}</div>
        )}
        {err && <div className="rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{err}</div>}
      </div>
    </Dialog>
  );
}

function BulkDialog({ open, ids, onClose, onDone }: { open: boolean; ids: string[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [status, setStatus] = useState<"reviewed" | "resolved" | "dismissed">("reviewed");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    if (note.trim().length < 2) return setErr("Укажите комментарий");
    try {
      const r = await api<{ updated: number; skipped: number }>("/api/anomalies/bulk", { body: { ids: ids.map(Number), status, resolution_note: note } });
      toast({ kind: "success", title: `Обновлено: ${r.updated}`, text: r.skipped ? `Пропущено ${r.skipped} (нет прав на категорию)` : undefined });
      onClose();
      onDone();
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`Изменить статус (${ids.length})`}
      width={480}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" onClick={submit}>
            Применить
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <Seg value={status} onChange={setStatus} options={[{ value: "reviewed", label: "Проверено" }, { value: "resolved", label: "Решено" }, { value: "dismissed", label: "Не ошибка" }]} />
        <Field label="Комментарий *">
          <textarea className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {err && <div className="rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{err}</div>}
      </div>
    </Dialog>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Inner />
    </Suspense>
  );
}

function MergeLink({ ids }: { ids: number[] }) {
  const { can } = useAuth();
  if (!can("animals:merge")) return null;
  return (
    <Link href={`/merge?target=${ids[0]}&source=${ids[1]}`} className="btn btn-secondary btn-sm">
      Сравнить и объединить вручную
    </Link>
  );
}

type MLContribution = { feature: string; label: string; value: number | null; reference: number | null; contribution: number };
function MLDetails({ details }: { details: Record<string, unknown> | null }) {
  if (!details) return null;
  const exp = details.explanation as { method: string; contributions: MLContribution[] } | undefined;
  const thr = details.threshold as { score: number; rule: string } | undefined;
  return (
    <div className="rounded-xl border border-line px-3.5 py-3 text-[12.5px]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">
          Модель {String(details.model)} v{String(details.version)}
        </span>
        <span className="tnum text-ink-2">
          оценка {Number(details.score).toFixed(3)} · порог {thr?.score} ({thr?.rule})
        </span>
        {details.data_origin && details.data_origin !== "real" ? <span className="text-warn">обучена на демо-данных</span> : null}
      </div>
      {exp && (
        <ul className="mt-2 space-y-0.5">
          {exp.contributions.slice(0, 5).map((c) => (
            <li key={c.feature} className="flex justify-between gap-3">
              <span className="text-ink-2">
                {c.contribution > 0 ? "↑" : "↓"} {c.label}
              </span>
              <span className="tnum">
                {c.value ?? "нет данных"}
                {c.reference != null ? <span className="text-ink-3"> / обычно {c.reference}</span> : null}
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-2 text-[11px] text-ink-3">
        {exp?.method}. Модель указывает на отклонение; подтвердить или отклонить находку может только специалист — решение станет обратной связью для модели.
      </div>
    </div>
  );
}
