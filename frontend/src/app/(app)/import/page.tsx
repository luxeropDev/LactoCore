"use client";

import { AlertTriangle, CheckCircle2, FileSpreadsheet, FlaskConical, Loader2, RotateCcw, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { Dialog } from "@/components/ui/Dialog";
import { PageHeader } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDateTime, fmtNum } from "@/lib/format";

type SheetPreview = { key: string; title: string; sheet_name: string; rows: number; columns: Record<string, string>; unmapped_columns: string[]; missing_required: string[]; invalid_dates: number; duplicate_rows: number; blank_identifiers: number; sample: Record<string, unknown>[]; diagnostics?: SheetDiagnostics };
type SheetDiagnostics = {
  header_row: number;
  duplicate_headers: string[];
  ambiguous_headers: { header: string; fields: string[]; used_as: string | null }[];
  unused_candidates: Record<string, string[]>;
  mapping_suggestions: { header: string; suggested_field: string }[];
  repeated_header_rows: number[];
  hidden_rows: { count: number; rows: number[] } | null;
  hidden_columns: string[] | null;
  merged_ranges: string[] | null;
  formula_cells: number;
  formulas_without_value: string[] | null;
  sheet_hidden: boolean;
};

/** Structural findings of the reader — shown, never silently resolved. */
function diagNotes(d?: SheetDiagnostics): string[] {
  if (!d) return [];
  const n: string[] = [];
  if (d.header_row > 1) n.push(`заголовок найден в строке ${d.header_row}`);
  if (d.duplicate_headers.length) n.push(`повторяющиеся заголовки: ${d.duplicate_headers.join(", ")} (сохранены как «… (2)»)`);
  for (const [f, hs] of Object.entries(d.unused_candidates)) n.push(`для поля «${f}» есть ещё столбцы: ${hs.join(", ")} — использован первый`);
  for (const a of d.ambiguous_headers) n.push(`«${a.header}» подходит к полям ${a.fields.join(" / ")}${a.used_as ? `, использован как «${a.used_as}»` : ""}`);
  for (const sg of d.mapping_suggestions) n.push(`«${sg.header}» похож на поле «${sg.suggested_field}» — не сопоставлен автоматически, переименуйте столбец при необходимости`);
  if (d.repeated_header_rows.length) n.push(`повторные строки заголовка пропущены: ${d.repeated_header_rows.slice(0, 10).join(", ")}`);
  if (d.hidden_rows) n.push(`скрытых строк: ${d.hidden_rows.count} (импортируются как обычные)`);
  if (d.hidden_columns?.length) n.push(`скрытые столбцы: ${d.hidden_columns.join(", ")}`);
  if (d.merged_ranges?.length) n.push(`объединённые ячейки: ${d.merged_ranges.slice(0, 5).join(", ")}${d.merged_ranges.length > 5 ? "…" : ""}`);
  if (d.formulas_without_value?.length) n.push(`формулы без сохранённого значения (пустые): ${d.formulas_without_value.slice(0, 8).join(", ")}`);
  else if (d.formula_cells) n.push(`формул: ${d.formula_cells} (используются сохранённые значения)`);
  if (d.sheet_hidden) n.push("лист скрыт в книге");
  return n;
}
type Preview = {
  file_hash: string;
  sheets: SheetPreview[];
  missing_sheets: string[];
  unknown_sheets: string[];
  duplicate_sheets?: { sheet: string; type: string; imported_sheet: string }[];
  legend_sheets: string[];
  total_rows: number;
  can_import: boolean;
  already_imported?: { job_id: number; at: string; note: string };
  dataset?: { demo_animals: number; other_animals: number; has_demo: boolean; has_real: boolean };
  requires_demo_replacement?: boolean;
  blocked_reason?: string;
  dry_run?: { state: "running" | "done" | "failed"; summary?: Summary; error?: string; finished_at?: string };
  conflicts: {
    inzh_status?: Record<string, number>;
    duplicate_inzh?: { inzh: string; records: { row: number; inventory: string; name: string; birth_date: string; inzh_raw: string }[] }[];
    duplicate_inzh_count?: number;
    reused_inventory?: { inventory: string; records: { row: number; inzh: string | null; inzh_raw: string | null; name: string; birth_date: string; status: string }[] }[];
    reused_inventory_count?: number;
    malformed_examples?: { row: number; raw: string; note: string }[];
  };
};
type Job = {
  id: number;
  filename: string;
  is_demo: boolean;
  status: string;
  progress: number;
  stage: string | null;
  error: string | null;
  username: string | null;
  created_at: string;
  finished_at: string | null;
  preview: Preview | null;
  summary: Summary | null;
};
type Summary = {
  sheets: { sheet: string; imported: number; review: number; matched?: number; updated?: number; skipped: number; duplicates: number; errors: number }[];
  totals: { imported: number; review: number; matched?: number; updated?: number; skipped: number; duplicates: number; errors?: number; warnings?: number };
  resolution?: Record<string, number>;
  issues_by_code: Record<string, number>;
  anomalies: { detected: number | null; new?: number; by_severity?: Record<string, number> };
  purged_demo?: { animals: number; events: number };
};
const JOB_STATUS: Record<string, string> = {
  previewed: "Предпросмотр",
  queued: "В очереди",
  running: "Выполняется",
  completed: "Завершён",
  failed: "Ошибка",
  purged: "Демо-данные удалены",
};

const INZH_LABEL: Record<string, string> = { valid: "Корректные", repaired: "Восстановлен префикс", malformed: "Некорректные", missing: "Не указаны" };

export default function ImportPage() {
  const toast = useToast();
  const { can } = useAuth();
  const jobs = useApi<Job[]>("/api/imports");
  const dataset = useApi<{ demo_animals: number; other_animals: number; has_demo: boolean; has_real: boolean }>("/api/imports/dataset");
  const [confirmReplace, setConfirmReplace] = useState(false);
  const [confirmPurge, setConfirmPurge] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [ptab, setPtab] = useState<"sheets" | "conflicts">("sheets");
  const input = useRef<HTMLInputElement>(null);

  const analysing = job?.status === "previewed" && job.preview?.dry_run?.state === "running";
  useEffect(() => {
    if (!job || !(["queued", "running"].includes(job.status) || analysing)) return;
    const t = setInterval(async () => {
      const j = await api<Job>(`/api/imports/${job.id}`);
      setJob(j);
      if (j.status === "completed") {
        toast({ kind: "success", title: "Импорт завершён", text: `Создано записей: ${fmtNum(j.summary?.totals.imported)}` });
        ["/api/animals", "/api/herd", "/api/anomalies", "/api/settings", "/api/imports", "/api/identity"].forEach(invalidate);
        jobs.reload();
        dataset.reload();
      }
      if (j.status === "failed") jobs.reload();
    }, 1500);
    return () => clearInterval(t);
  }, [job, analysing, toast, jobs, dataset]);

  /** Start the server-side dry run: the real pipeline in a rolled-back transaction. */
  const analyse = async (j: Job) => {
    if (!j.preview?.can_import) return j;
    try {
      return await api<Job>(`/api/imports/${j.id}/dry-run`, { method: "POST" });
    } catch {
      return j;
    }
  };

  const upload = async (file: File) => {
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      setJob(await analyse(await api<Job>("/api/imports", { form: fd })));
      setPtab("sheets");
    } catch (e) {
      toast({ kind: "error", title: "Файл не принят", text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  const demo = async () => {
    setBusy(true);
    try {
      setJob(await analyse(await api<Job>("/api/imports/demo", { method: "POST" })));
    } catch (e) {
      toast({ kind: "error", title: "Ошибка", text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  const run = async (replaceDemo = false) => {
    if (!job) return;
    if (job.preview?.requires_demo_replacement && !replaceDemo) {
      setConfirmReplace(true);
      return;
    }
    try {
      setConfirmReplace(false);
      setJob(await api<Job>(`/api/imports/${job.id}/run`, { method: "POST", query: { replace_demo: replaceDemo || undefined } }));
    } catch (e) {
      toast({ kind: "error", title: "Импорт не запущен", text: (e as ApiError).message });
    }
  };
  const purge = async () => {
    try {
      const r = await api<{ animals: number; events: number }>("/api/imports/demo/purge", { method: "POST" });
      setConfirmPurge(false);
      toast({ kind: "success", title: "Демо-данные удалены", text: `Животных: ${fmtNum(r.animals)}, событий: ${fmtNum(r.events)}` });
      ["/api/animals", "/api/herd", "/api/anomalies", "/api/settings", "/api/imports", "/api/identity", "/api/milk-safety"].forEach(invalidate);
      dataset.reload();
      jobs.reload();
    } catch (e) {
      toast({ kind: "error", title: "Не удалось удалить", text: (e as ApiError).message });
    }
  };
  const p = job?.preview;
  return (
    <div className="anim-fade-up">
      <PageHeader
        title="Импорт Excel"
        description="Загрузка исходной книги «Кейс 1. Набор данных.xlsx»: проверка листов и столбцов, нормализация, сопоставление идентификаторов по ИНЖ и жизненному циклу, отчёт об ошибках. Повторная загрузка того же файла не создаёт дублей."
        actions={
          job && (
            <button className="btn btn-secondary" onClick={() => setJob(null)}>
              <RotateCcw size={15} /> Новая загрузка
            </button>
          )
        }
      />

      {!job && (
        <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              const f = e.dataTransfer.files[0];
              if (f) upload(f);
            }}
            className={cx("card flex min-h-[280px] flex-col items-center justify-center border-2 border-dashed p-10 text-center transition-colors", drag ? "border-accent bg-accent-soft" : "border-line-strong")}
          >
            {busy ? (
              <>
                <Loader2 size={28} className="animate-spin text-accent" />
                <div className="mt-3 text-[14px] font-medium">Чтение книги и проверка структуры…</div>
              </>
            ) : (
              <>
                <div className="flex size-12 items-center justify-center rounded-2xl bg-fill text-ink-2">
                  <Upload size={22} />
                </div>
                <div className="mt-4 text-[16px] font-semibold">Перетащите файл .xlsx сюда</div>
                <div className="mt-1 text-[13px] text-ink-2">или выберите на компьютере · до 40 МБ</div>
                <button className="btn btn-primary mt-5" onClick={() => input.current?.click()}>
                  <FileSpreadsheet size={15} /> Выбрать файл
                </button>
                <input ref={input} type="file" accept=".xlsx,.xlsm" className="hidden" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
              </>
            )}
          </div>
          <div className="space-y-4">
            {dataset.data?.has_demo && (
              <div className="card card-pad">
                <div className="flex items-center gap-2">
                  <span className="pill border border-warn/20 bg-warn-soft text-warn">Демо-данные</span>
                </div>
                <p className="mt-2 text-[12.5px] text-ink-2">
                  В базе {fmtNum(dataset.data.demo_animals)} животных из демонстрационной книги. Реальная книга не смешивается с ними: при импорте демо-данные
                  будут удалены (с подтверждением руководителя).
                </p>
                {can("settings:write") && (
                  <button className="btn btn-secondary btn-sm mt-3 w-full text-crit" onClick={() => setConfirmPurge(true)}>
                    <Trash2 size={14} /> Удалить демо-данные
                  </button>
                )}
              </div>
            )}
            <div className="card card-pad">
              <div className="flex items-center gap-2">
                <FlaskConical size={16} className="text-ink-3" />
                <h3 className="section-title">Демонстрационная книга</h3>
              </div>
              <p className="mt-2 text-[12.5px] text-ink-2">
                Синтетические данные со структурой кейса и типичными проблемами: повторно использованные инв. № (1027, 1042, 1064, 1178, 2985), искажённые ИНЖ, варианты названий пород и групп, разные форматы дат, двойни, противоречия статусов.
              </p>
              <button className="btn btn-secondary mt-3 w-full" onClick={demo} disabled={busy || dataset.data?.has_real}>
                Проверить демо-книгу
              </button>
            </div>
            <div className="card card-pad text-[12.5px] text-ink-2">
              <h3 className="section-title mb-2">Ожидаемые листы</h3>
              <div className="flex flex-wrap gap-1.5">
                {["Реестр", "Осеменения", "Отёлы", "Контрольные дойки", "Ветжурнал", "Ветмероприятия", "Перемещения", "Выбытие", "Быки"].map((s) => (
                  <Pill key={s}>{s}</Pill>
                ))}
              </div>
              <p className="mt-3">Названия столбцов распознаются по синонимам («Инв. №», «Инвентарный номер»…). Неизвестные столбцы сохраняются в исходных данных записи.</p>
            </div>
          </div>
        </div>
      )}

      {job && (
        <div className="space-y-4">
          <div className="card card-pad flex flex-wrap items-center gap-4">
            <FileSpreadsheet size={22} className="text-ink-2" />
            <div className="min-w-0 flex-1">
              <div className="truncate font-semibold">{job.filename}</div>
              <div className="text-[12.5px] text-ink-3">
                {p ? `${p.sheets.length} листов · ${fmtNum(p.total_rows)} строк` : ""} · загружен {fmtDateTime(job.created_at)}
                {job.is_demo && " · демо-данные"}
              </div>
            </div>
            <Pill tone={job.status === "completed" ? "ok" : job.status === "failed" ? "crit" : job.status === "previewed" ? "info" : "accent"} dot>
              {JOB_STATUS[job.status] || job.status}
            </Pill>
            {job.status === "previewed" && (
              <button className="btn btn-primary" onClick={() => run()} disabled={!p?.can_import || analysing}>
                {analysing ? "Идёт проверочный прогон…" : "Подтвердить импорт"}
              </button>
            )}
          </div>

          {["queued", "running"].includes(job.status) && (
            <div className="card card-pad">
              <div className="flex items-center justify-between text-[13.5px]">
                <span className="flex items-center gap-2 font-medium">
                  <Loader2 size={15} className="animate-spin text-accent" /> {job.stage}
                </span>
                <span className="tnum text-ink-2">{job.progress}%</span>
              </div>
              <div className="track mt-3 h-2">
                <div className="bar-fill h-full transition-[width] duration-500" style={{ width: `${job.progress}%` }} />
              </div>
              <p className="mt-2 text-[12px] text-ink-3">Импорт выполняется в одной транзакции: при ошибке данные не будут частично записаны.</p>
            </div>
          )}
          {job.status === "failed" && <div className="card card-pad border-crit/30 bg-crit-soft text-[13.5px] text-crit">Импорт не выполнен: {job.error}. Данные не изменены.</div>}
          {job.status === "completed" && job.summary && <SummaryView job={job} />}

          {p && job.status === "previewed" && (
            <>
              {p.blocked_reason && (
                <div className="flex items-start gap-3 rounded-[var(--r-xl)] border border-crit/30 bg-crit-soft p-4 text-[13px] text-crit">
                  <AlertTriangle size={16} className="mt-0.5 shrink-0" />
                  {p.blocked_reason}
                </div>
              )}
              {p.requires_demo_replacement && (
                <div className="flex items-start gap-3 rounded-[var(--r-xl)] border border-warn/30 bg-warn-soft p-4 text-[13px]">
                  <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warn" />
                  <span>
                    В базе загружены демонстрационные данные ({fmtNum(p.dataset?.demo_animals)} животных). Реальная книга импортируется только после их удаления —
                    {can("settings:write") ? " это будет предложено при подтверждении импорта." : " обратитесь к руководителю."}
                  </span>
                </div>
              )}
              <DryRun dr={p.dry_run} totalRows={p.total_rows} onRetry={async () => setJob(await analyse(job))} />
              {p.already_imported && (
                <div className="flex items-start gap-3 rounded-[var(--r-xl)] border border-info/30 bg-info-soft p-4 text-[13px]">
                  <AlertTriangle size={16} className="mt-0.5 shrink-0 text-info" />
                  {p.already_imported.note}
                </div>
              )}
              {(p.missing_sheets.length > 0 || p.unknown_sheets.length > 0) && (
                <div className="rounded-[var(--r-xl)] border border-warn/30 bg-warn-soft p-4 text-[13px]">
                  {p.missing_sheets.length > 0 && <div>Не найдены листы: {p.missing_sheets.join(", ")} — соответствующие данные не будут загружены.</div>}
                  {p.unknown_sheets.length > 0 && <div>Нераспознанные листы (пропущены): {p.unknown_sheets.join(", ")}</div>}
                  {(p.duplicate_sheets || []).map((d) => (
                    <div key={d.sheet}>
                      Лист «{d.sheet}» распознан как «{d.type}», но этот тип уже загружается из «{d.imported_sheet}» — второй лист не импортируется. Объедините листы в один.
                    </div>
                  ))}
                </div>
              )}
              <Tabs value={ptab} onChange={setPtab} tabs={[{ value: "sheets", label: "Листы и столбцы" }, { value: "conflicts", label: "Идентификаторы и конфликты" }]} />
              {ptab === "sheets" ? (
                <div className="card overflow-hidden">
                  <div className="overflow-x-auto">
                    <table className="table min-w-[900px]">
                      <thead>
                        <tr>
                          <th>Лист</th>
                          <th style={{ textAlign: "right" }}>Строк</th>
                          <th>Распознано столбцов</th>
                          <th>Проблемы</th>
                          <th>Нераспознанные столбцы и структура</th>
                        </tr>
                      </thead>
                      <tbody>
                        {p.sheets.map((s) => (
                          <tr key={s.key}>
                            <td>
                              <div className="font-medium">{s.title}</div>
                              {s.sheet_name !== s.title && <div className="text-[11.5px] text-ink-3">в файле: «{s.sheet_name}»</div>}
                            </td>
                            <td align="right" className="tnum">
                              {fmtNum(s.rows)}
                            </td>
                            <td className="text-ink-2">{Object.keys(s.columns).length}</td>
                            <td>
                              <div className="flex flex-wrap gap-1">
                                {s.missing_required.length > 0 && <Pill tone="crit">нет обязательных: {s.missing_required.join(", ")}</Pill>}
                                {s.invalid_dates > 0 && <Pill tone="warn">некорр. дат: {s.invalid_dates}</Pill>}
                                {s.duplicate_rows > 0 && <Pill tone="info">дубликатов строк: {s.duplicate_rows}</Pill>}
                                {s.blank_identifiers > 0 && <Pill tone="neutral">без инв. №: {s.blank_identifiers}</Pill>}
                                {!s.missing_required.length && !s.invalid_dates && !s.duplicate_rows && !s.blank_identifiers && <Pill tone="ok">OK</Pill>}
                              </div>
                            </td>
                            <td className="text-[12px] text-ink-3">
                              {s.unmapped_columns.join(", ") || "—"}
                              {diagNotes(s.diagnostics).length > 0 && (
                                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11.5px] text-warn">
                                  {diagNotes(s.diagnostics).map((t) => (
                                    <li key={t}>{t}</li>
                                  ))}
                                </ul>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <Conflicts c={p.conflicts} />
              )}
            </>
          )}
        </div>
      )}

      <Dialog
        open={confirmReplace}
        onClose={() => setConfirmReplace(false)}
        title="Заменить демонстрационные данные?"
        description="Демо-данные и реальная книга не хранятся вместе."
        footer={
          <>
            <button className="btn btn-ghost" onClick={() => setConfirmReplace(false)}>
              Отмена
            </button>
            <button className="btn btn-danger" onClick={() => run(true)} disabled={!can("settings:write")}>
              Удалить демо-данные и импортировать
            </button>
          </>
        }
      >
        <div className="space-y-2 text-[13.5px] text-ink-2">
          <p>
            Перед импортом будут удалены все записи демонстрационной книги ({fmtNum(p?.dataset?.demo_animals)} животных, их события, ограничения и замечания), а
            также записи, внесённые вручную по демо-животным. История заданий импорта сохраняется.
          </p>
          <p>Удаление и импорт выполняются в одной транзакции: если импорт завершится ошибкой, демо-данные останутся на месте.</p>
          {!can("settings:write") && <p className="text-crit">Подтвердить замену может только руководитель.</p>}
        </div>
      </Dialog>
      <Dialog
        open={confirmPurge}
        onClose={() => setConfirmPurge(false)}
        title="Удалить демонстрационные данные?"
        footer={
          <>
            <button className="btn btn-ghost" onClick={() => setConfirmPurge(false)}>
              Отмена
            </button>
            <button className="btn btn-danger" onClick={purge}>
              Удалить безвозвратно
            </button>
          </>
        }
      >
        <p className="text-[13.5px] text-ink-2">
          Будут удалены {fmtNum(dataset.data?.demo_animals)} демо-животных со всеми событиями, ограничениями на молоко и замечаниями, а также записи, внесённые
          вручную по этим животным. Действие нельзя отменить; запись о нём попадёт в журнал аудита.
        </p>
      </Dialog>

      <section className="card mt-6 overflow-hidden">
        <div className="px-5 pt-4 pb-2">
          <h3 className="section-title">История импортов</h3>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Файл</th>
              <th>Пользователь</th>
              <th>Создан</th>
              <th>Статус</th>
              <th style={{ textAlign: "right" }}>Импортировано</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {jobs.data?.map((j) => (
              <tr key={j.id}>
                <td>
                  <span className="font-medium">{j.filename}</span> {j.is_demo && <Pill tone="warn">демо</Pill>}
                </td>
                <td className="text-ink-2">{j.username}</td>
                <td className="tnum text-ink-2">{fmtDateTime(j.created_at)}</td>
                <td>
                  <Pill tone={j.status === "completed" ? "ok" : j.status === "failed" ? "crit" : "neutral"}>{JOB_STATUS[j.status] || j.status}</Pill>
                </td>
                <td align="right" className="tnum">
                  {fmtNum(j.summary?.totals.imported)}
                </td>
                <td align="right">
                  {j.status === "completed" && (
                    <button className="btn btn-ghost btn-sm" onClick={() => download(`/api/imports/${j.id}/report.xlsx`, "report.xlsx")}>
                      Отчёт
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function Conflicts({ c }: { c: Preview["conflicts"] }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="card card-pad">
        <h3 className="section-title">ИНЖ в реестре</h3>
        <ul className="mt-3 space-y-2 text-[13px]">
          {Object.entries(c.inzh_status || {}).map(([k, v]) => (
            <li key={k} className="flex justify-between">
              <span className="text-ink-2">{INZH_LABEL[k] || k}</span>
              <span className="tnum font-medium">{fmtNum(v)}</span>
            </li>
          ))}
        </ul>
        {c.malformed_examples && c.malformed_examples.length > 0 && (
          <>
            <div className="eyebrow mt-4 mb-2">Примеры исправлений и ошибок</div>
            <ul className="space-y-1 text-[12.5px]">
              {c.malformed_examples.slice(0, 10).map((m) => (
                <li key={m.row} className="flex gap-2">
                  <span className="tnum w-14 shrink-0 text-ink-3">стр. {m.row}</span>
                  <span className="font-mono">{m.raw}</span>
                  <span className="text-ink-3">— {m.note}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      <div className="card card-pad">
        <h3 className="section-title">Дубликаты ИНЖ ({c.duplicate_inzh_count ?? 0})</h3>
        <p className="mb-3 text-[12.5px] text-ink-3">Записи с одинаковым ИНЖ, но разными данными, не объединяются автоматически — они будут вынесены на проверку.</p>
        {c.duplicate_inzh?.map((d) => (
          <div key={d.inzh} className="mb-2 rounded-xl border border-line p-3 text-[12.5px]">
            <div className="font-mono font-medium">{d.inzh}</div>
            {d.records.map((r) => (
              <div key={r.row} className="text-ink-2">
                стр. {r.row}: инв. {r.inventory} · {r.name} · {r.birth_date}
              </div>
            ))}
          </div>
        ))}
      </div>
      <div className="card card-pad lg:col-span-2">
        <h3 className="section-title">Повторно использованные инвентарные номера ({c.reused_inventory_count ?? 0})</h3>
        <p className="mb-3 text-[12.5px] text-ink-3">События с такими номерами будут привязаны к животному, которому номер принадлежал на дату события (по датам рождения/поступления и выбытия).</p>
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {c.reused_inventory?.slice(0, 12).map((r) => (
            <div key={r.inventory} className="rounded-xl border border-line p-3 text-[12.5px]">
              <div className="tnum font-semibold">Инв. № {r.inventory}</div>
              {r.records.map((x) => (
                <div key={x.row} className="text-ink-2">
                  {x.name || "—"} · р. {x.birth_date || "—"} · {x.status || "—"}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function SummaryView({ job }: { job: Job }) {
  const s = job.summary!;
  return (
    <div className="space-y-4">
      {s.purged_demo && (
        <div className="rounded-[var(--r-xl)] border border-info/30 bg-info-soft p-4 text-[13px]">
          Перед импортом удалены демо-данные: {fmtNum(s.purged_demo.animals)} животных, {fmtNum(s.purged_demo.events)} событий.
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
        {[
          ["Создано записей", s.totals.imported, "ok"],
          ["Сопоставлено с существующими", (s.totals.matched || 0) + (s.totals.updated || 0), ""],
          ["На проверку", s.totals.review, "warn"],
          ["Пропущено (уже было)", s.totals.skipped, ""],
          ["Дубликаты строк", s.totals.duplicates, ""],
          ["Обнаружено аномалий", s.anomalies.detected, "warn"],
        ].map(([l, v, t]) => (
          <div key={l as string} className="card card-pad">
            <div className="text-[12.5px] text-ink-2">{l}</div>
            <div className={cx("tnum mt-2 text-[24px] font-semibold", t === "ok" && "text-ok")}>{fmtNum(v as number)}</div>
          </div>
        ))}
      </div>
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4 pb-2">
          <h3 className="section-title flex items-center gap-2">
            <CheckCircle2 size={16} className="text-ok" /> Результаты по листам
          </h3>
          <div className="flex gap-2">
            <button className="btn btn-secondary btn-sm" onClick={() => download(`/api/imports/${job.id}/report.xlsx`, "report.xlsx")}>
              Скачать отчёт (XLSX)
            </button>
            <Link href="/quality" className="btn btn-primary btn-sm">
              Перейти к проверке данных
            </Link>
          </div>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Лист</th>
              <th style={{ textAlign: "right" }}>Создано</th>
              <th style={{ textAlign: "right" }}>Сопоставлено</th>
              <th style={{ textAlign: "right" }}>На проверку</th>
              <th style={{ textAlign: "right" }}>Пропущено</th>
              <th style={{ textAlign: "right" }}>Дубликаты</th>
            </tr>
          </thead>
          <tbody className="tnum">
            {s.sheets.map((x) => (
              <tr key={x.sheet}>
                <td className="font-sans font-medium">{x.sheet}</td>
                <td align="right">{fmtNum(x.imported)}</td>
                <td align="right">{fmtNum((x.matched || 0) + (x.updated || 0))}</td>
                <td align="right" className={x.review ? "text-warn" : ""}>
                  {fmtNum(x.review)}
                </td>
                <td align="right">{fmtNum(x.skipped)}</td>
                <td align="right">{fmtNum(x.duplicates)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ReviewRows jobId={job.id} />
    </div>
  );
}

function ReviewRows({ jobId }: { jobId: number }) {
  const { data } = useApi<{ total: number; items: { id: number; sheet: string; row: number; message: string | null; raw: Record<string, unknown> }[] }>(`/api/imports/${jobId}/records?status=review&page_size=50`);
  if (!data || data.total === 0) return null;
  return (
    <div className="card overflow-hidden">
      <div className="px-5 pt-4 pb-2">
        <h3 className="section-title">Строки, требующие ручной проверки ({data.total})</h3>
        <p className="text-[12.5px] text-ink-3">Сохранены в базе со ссылкой на источник; связь с животным установлена с низкой уверенностью или не установлена.</p>
      </div>
      <div className="max-h-[420px] overflow-auto">
        <table className="table dense">
          <thead>
            <tr>
              <th>Лист</th>
              <th>Строка</th>
              <th>Причина</th>
              <th>Исходные значения</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.id}>
                <td>{r.sheet}</td>
                <td className="tnum">{r.row}</td>
                <td className="text-ink-2">{r.message || "—"}</td>
                <td className="max-w-[420px] truncate font-mono text-[11.5px] text-ink-3">{Object.entries(r.raw || {}).filter(([, v]) => v != null).map(([k, v]) => `${k}: ${v}`).join(" · ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const RES_LABEL: Record<string, string> = {
  resolved: "Связано уверенно",
  resolved_low: "Низкая уверенность",
  ambiguous: "Неоднозначно",
  unresolved: "Животное не найдено",
};

/** Result of the server-side dry run (real pipeline, rolled back) — not an estimate. */
function DryRun({ dr, totalRows, onRetry }: { dr?: Preview["dry_run"]; totalRows: number; onRetry: () => void }) {
  if (!dr) return null;
  if (dr.state === "running")
    return (
      <div className="card card-pad flex items-center gap-3 text-[13.5px]">
        <Loader2 size={16} className="animate-spin text-ink-2" />
        <div>
          <div className="font-medium">Проверочный прогон импорта…</div>
          <div className="text-[12.5px] text-ink-3">Книга обрабатывается той же логикой, что и при импорте, но ничего не записывается. Для большой книги это около минуты.</div>
        </div>
      </div>
    );
  if (dr.state === "failed")
    return (
      <div className="card card-pad flex items-center justify-between gap-3 text-[13px]">
        <span className="text-crit">Проверочный прогон не выполнен: {dr.error}</span>
        <button className="btn btn-secondary btn-sm" onClick={onRetry}>
          Повторить
        </button>
      </div>
    );
  const s = dr.summary!;
  const t = s.totals;
  const res = s.resolution || {};
  const cells: [string, number | undefined, string?, string?][] = [
    ["Строк в книге", totalRows],
    ["Будет создано", t.imported, "ok", "новые животные и события"],
    ["Совпадёт с базой", t.matched, undefined, "запись уже есть — не дублируется"],
    ["Дополнит записи", t.updated, undefined, "заполнит пустые поля реестра"],
    ["Уже импортировано", t.skipped, undefined, "та же строка загружалась ранее"],
    ["На ручную проверку", t.review, "warn", "неуверенная привязка к животному"],
    ["Дубликаты строк", t.duplicates, undefined, "полные копии внутри файла"],
    ["Ошибки / предупреждения", undefined, undefined, `${fmtNum(t.errors)} / ${fmtNum(t.warnings)}`],
  ];
  return (
    <div className="card card-pad">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="section-title">Результат проверочного прогона</h3>
        <span className="text-[12px] text-ink-3">рассчитано по фактической логике импорта · в базу ничего не записано</span>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
        {cells.map(([l, v, tone, hint]) => (
          <div key={l}>
            <div className="text-[12.5px] text-ink-2">{l}</div>
            <div className={cx("tnum mt-1 text-[22px] leading-none font-semibold", tone === "ok" && "text-ok", tone === "warn" && v ? "text-warn" : "")}>
              {v === undefined ? hint : fmtNum(v)}
            </div>
            {v !== undefined && hint && <div className="mt-1 text-[11.5px] text-ink-3">{hint}</div>}
          </div>
        ))}
      </div>
      {Object.keys(res).length > 0 && (
        <div className="mt-5 border-t border-line-soft pt-4">
          <div className="eyebrow mb-2">Сопоставление событий с животными</div>
          <div className="flex flex-wrap gap-2">
            {Object.entries(res).map(([k, v]) => (
              <Pill key={k} tone={k === "resolved" ? "ok" : k === "resolved_low" ? "info" : k === "ambiguous" ? "warn" : "crit"}>
                {RES_LABEL[k] || k}: {fmtNum(v)}
              </Pill>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
