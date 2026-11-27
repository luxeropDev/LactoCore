"use client";

import { AlertTriangle, CheckCircle2, FileSpreadsheet, FlaskConical, Loader2, RotateCcw, Upload } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { PageHeader } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError, download } from "@/lib/api";
import { cx, fmtDateTime, fmtNum } from "@/lib/format";

type SheetPreview = { key: string; title: string; sheet_name: string; rows: number; columns: Record<string, string>; unmapped_columns: string[]; missing_required: string[]; invalid_dates: number; duplicate_rows: number; blank_identifiers: number; sample: Record<string, unknown>[] };
type Preview = {
  file_hash: string;
  sheets: SheetPreview[];
  missing_sheets: string[];
  unknown_sheets: string[];
  legend_sheets: string[];
  total_rows: number;
  can_import: boolean;
  already_imported?: { job_id: number; at: string; note: string };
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
  summary: {
    sheets: { sheet: string; imported: number; review: number; skipped: number; duplicates: number; errors: number }[];
    totals: { imported: number; review: number; skipped: number; duplicates: number };
    issues_by_code: Record<string, number>;
    anomalies: { detected: number; new: number; by_severity: Record<string, number> };
  } | null;
};

const INZH_LABEL: Record<string, string> = { valid: "Корректные", repaired: "Восстановлен префикс", malformed: "Некорректные", missing: "Не указаны" };

export default function ImportPage() {
  const toast = useToast();
  const jobs = useApi<Job[]>("/api/imports");
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [ptab, setPtab] = useState<"sheets" | "conflicts">("sheets");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    const t = setInterval(async () => {
      const j = await api<Job>(`/api/imports/${job.id}`);
      setJob(j);
      if (j.status === "completed") {
        toast({ kind: "success", title: "Импорт завершён", text: `Импортировано ${fmtNum(j.summary?.totals.imported)} строк` });
        ["/api/animals", "/api/herd", "/api/anomalies", "/api/settings"].forEach(invalidate);
        jobs.reload();
      }
      if (j.status === "failed") jobs.reload();
    }, 1200);
    return () => clearInterval(t);
  }, [job, toast, jobs]);

  const upload = async (file: File) => {
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      setJob(await api<Job>("/api/imports", { form: fd }));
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
      setJob(await api<Job>("/api/imports/demo", { method: "POST" }));
    } catch (e) {
      toast({ kind: "error", title: "Ошибка", text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  const run = async () => {
    if (!job) return;
    try {
      setJob(await api<Job>(`/api/imports/${job.id}/run`, { method: "POST" }));
    } catch (e) {
      toast({ kind: "error", title: "Импорт не запущен", text: (e as ApiError).message });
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
            className={cx("card flex min-h-[280px] flex-col items-center justify-center border-2 border-dashed p-10 text-center transition-colors", drag ? "border-accent bg-accent-soft/40" : "border-line-strong")}
          >
            {busy ? (
              <>
                <Loader2 size={28} className="animate-spin text-accent" />
                <div className="mt-3 text-[14px] font-medium">Чтение книги и проверка структуры…</div>
              </>
            ) : (
              <>
                <div className="flex size-12 items-center justify-center rounded-2xl bg-accent-soft text-accent">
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
            <div className="card card-pad">
              <div className="flex items-center gap-2">
                <FlaskConical size={16} className="text-ink-3" />
                <h3 className="section-title">Демонстрационная книга</h3>
              </div>
              <p className="mt-2 text-[12.5px] text-ink-2">
                Синтетические данные со структурой кейса и типичными проблемами: повторно использованные инв. № (1027, 1042, 1064, 1178, 2985), искажённые ИНЖ, варианты названий пород и групп, разные форматы дат, двойни, противоречия статусов.
              </p>
              <button className="btn btn-secondary mt-3 w-full" onClick={demo} disabled={busy}>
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
            <FileSpreadsheet size={22} className="text-accent" />
            <div className="min-w-0 flex-1">
              <div className="truncate font-semibold">{job.filename}</div>
              <div className="text-[12.5px] text-ink-3">
                {p ? `${p.sheets.length} листов · ${fmtNum(p.total_rows)} строк` : ""} · загружен {fmtDateTime(job.created_at)}
                {job.is_demo && " · демо-данные"}
              </div>
            </div>
            <Pill tone={job.status === "completed" ? "ok" : job.status === "failed" ? "crit" : job.status === "previewed" ? "info" : "accent"} dot>
              {{ previewed: "Предпросмотр", queued: "В очереди", running: "Выполняется", completed: "Завершён", failed: "Ошибка" }[job.status] || job.status}
            </Pill>
            {job.status === "previewed" && (
              <button className="btn btn-primary" onClick={run} disabled={!p?.can_import}>
                Подтвердить импорт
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
              <div className="mt-3 h-2 overflow-hidden rounded-full bg-sunken">
                <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${job.progress}%` }} />
              </div>
              <p className="mt-2 text-[12px] text-ink-3">Импорт выполняется в одной транзакции: при ошибке данные не будут частично записаны.</p>
            </div>
          )}
          {job.status === "failed" && <div className="card card-pad border-crit/30 bg-crit-soft text-[13.5px] text-crit">Импорт не выполнен: {job.error}. Данные не изменены.</div>}
          {job.status === "completed" && job.summary && <Summary job={job} />}

          {p && job.status === "previewed" && (
            <>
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
                          <th>Нераспознанные столбцы</th>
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
                            <td className="text-[12px] text-ink-3">{s.unmapped_columns.join(", ") || "—"}</td>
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
                  <Pill tone={j.status === "completed" ? "ok" : j.status === "failed" ? "crit" : "neutral"}>{j.status}</Pill>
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

function Summary({ job }: { job: Job }) {
  const s = job.summary!;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {[
          ["Импортировано", s.totals.imported, "ok"],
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
              <th style={{ textAlign: "right" }}>Импортировано</th>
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
