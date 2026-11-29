"use client";

import { ArrowUp, Code2, Download, Info, Loader2, Lock, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { BarList } from "@/components/charts/Charts";
import { Pill } from "@/components/ui/Badges";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { cx, fmtDate, fmtDateTime, fmtNum } from "@/lib/format";

type Answer = {
  status: "ok" | "not_understood" | "forbidden" | "invalid_params" | "no_model" | "refused_action" | "timeout" | "db_error" | "error";
  engine: string;
  intent?: string;
  intent_description?: string;
  params?: Record<string, unknown>;
  title?: string;
  answer: string;
  columns?: { key: string; label: string; type?: string }[];
  rows?: Record<string, unknown>[];
  row_count?: number;
  truncated?: boolean;
  sql?: string;
  tables?: string[];
  notes?: string[];
  suggestions?: string[];
  supported?: { description: string; example: string }[];
  duration_ms?: number;
  basis?: "data" | "rule" | "ml";
  methodology?: string | null;
  chart?: { type: "bar"; x: string; y: string } | null;
  links?: { label: string; href: string }[];
  period?: string | null;
  source?: { tables: string[]; data_origin: string; data_as_of: string };
  models?: { name: string; title: string; version: number; data_origin: string | null; trained_at: string | null; limitations: string[] }[] | null;
};

const BASIS: Record<string, { label: string; tone: "neutral" | "info" | "accent" }> = {
  data: { label: "Данные учёта", tone: "neutral" },
  rule: { label: "Правило (не ML)", tone: "info" },
  ml: { label: "ML-модель", tone: "accent" },
};
type Msg = { role: "user" | "assistant"; text?: string; answer?: Answer; error?: string };
type Status = { llm_enabled: boolean; provider: string | null; model: string | null; fallback: string; suggestions: string[]; intents: { name: string; description: string; allowed: boolean; examples: string[] }[] };

function exportCsv(a: Answer) {
  if (!a.columns || !a.rows) return;
  const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [a.columns.map((c) => esc(c.label)).join(";"), ...a.rows.map((r) => a.columns!.map((c) => esc(r[c.key])).join(";"))];
  const blob = new Blob(["﻿" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const el = document.createElement("a");
  el.href = url;
  el.download = `lactocore-${a.intent}.csv`;
  el.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function Result({ a }: { a: Answer }) {
  const [sql, setSql] = useState(false);
  const [all, setAll] = useState(false);
  const rows = a.rows || [];
  const shown = all ? rows : rows.slice(0, 12);
  return (
    <div className="w-full max-w-[880px] space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone={a.status === "ok" ? "accent" : a.status === "forbidden" || a.status === "refused_action" ? "warn" : "neutral"}>{a.engine.startsWith("llm") ? `LLM · ${a.engine.slice(4)}` : "Встроенные правила"}</Pill>
        {a.intent_description && <span className="text-[12px] text-ink-3">Запрос: {a.intent_description}</span>}
        {a.duration_ms != null && <span className="tnum text-[12px] text-ink-3">· {a.duration_ms} мс</span>}
      </div>
      <div className="text-[14.5px] leading-relaxed">
        {(a.status === "forbidden" || a.status === "refused_action") && <Lock size={14} className="mr-1.5 inline text-warn" />}
        {a.answer}
      </div>
      {(a.basis || a.period || a.source) && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-ink-3">
          {a.basis && <Pill tone={BASIS[a.basis].tone}>{BASIS[a.basis].label}</Pill>}
          {a.period && <span>Период: {a.period}</span>}
          {a.source && <span>Источник: {a.source.data_origin}</span>}
        </div>
      )}
      {a.models && a.models.length > 0 && (
        <div className="rounded-xl border border-line px-3 py-2 text-[12px] text-ink-2">
          {a.models.map((m) => (
            <div key={m.name}>
              <span className="font-medium text-ink">{m.title}</span> · версия {m.version}
              {m.trained_at ? ` · обучена ${fmtDateTime(m.trained_at)}` : ""}
              {m.data_origin && m.data_origin !== "real" ? " · обучена на демо-данных" : ""}
            </div>
          ))}
          {a.models[0].limitations[0] && <div className="mt-1 text-ink-3">Ограничение: {a.models[0].limitations[0]}</div>}
        </div>
      )}
      {a.chart && rows.length > 1 && rows.length <= 20 && a.chart.x in rows[0] && (
        <div className="card card-pad">
          <BarList
            items={rows.map((r) => ({ label: String(r[a.chart!.x] ?? "—"), value: Number(r[a.chart!.y] ?? 0) }))}
            unit={a.columns?.find((c) => c.key === a.chart!.y)?.label}
            digits={1}
          />
        </div>
      )}
      {rows.length > 0 && a.columns && (
        <div className="card overflow-hidden">
          <div className="scroll-thin overflow-x-auto">
            <table className="table dense">
              <thead>
                <tr>
                  {a.columns.map((c) => (
                    <th key={c.key}>{c.label}</th>
                  ))}
                  {"animal_id" in rows[0] && <th />}
                </tr>
              </thead>
              <tbody>
                {shown.map((r, i) => (
                  <tr key={i}>
                    {a.columns!.map((c) => (
                      <td key={c.key} className="tnum">
                        {c.type === "date" ? fmtDate(r[c.key] as string) : typeof r[c.key] === "number" ? fmtNum(r[c.key] as number, Number.isInteger(r[c.key]) ? 0 : 1) : String(r[c.key] ?? "—")}
                      </td>
                    ))}
                    {"animal_id" in r && (
                      <td>
                        <Link href={`/animals/${r.animal_id}`} className="text-[12.5px] text-accent hover:underline">
                          Паспорт →
                        </Link>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between gap-2 border-t border-line px-3 py-2 text-[12.5px] text-ink-3">
            <span>
              {rows.length}
              {a.truncated ? "+ (ограничено)" : ""} строк
            </span>
            <span className="flex gap-1.5">
              {rows.length > 12 && (
                <button className="btn btn-ghost btn-sm" onClick={() => setAll((x) => !x)}>
                  {all ? "Свернуть" : "Показать все"}
                </button>
              )}
              <button className="btn btn-ghost btn-sm" onClick={() => exportCsv(a)}>
                <Download size={13} /> CSV
              </button>
            </span>
          </div>
        </div>
      )}
      {a.links && a.links.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {a.links.map((l) => (
            <Link key={l.href} href={l.href} className="btn btn-secondary btn-sm">
              {l.label} →
            </Link>
          ))}
        </div>
      )}
      {a.methodology && <div className="text-[12.5px] text-ink-3">Методика: {a.methodology}</div>}
      {(a.notes?.length || a.sql) && (
        <div className="space-y-1.5 text-[12.5px] text-ink-3">
          {a.notes?.map((n) => (
            <div key={n} className="flex gap-1.5">
              <Info size={13} className="mt-0.5 shrink-0" /> {n}
            </div>
          ))}
          {a.sql && (
            <div>
              <button className="inline-flex items-center gap-1.5 hover:text-ink" onClick={() => setSql((s) => !s)}>
                <Code2 size={13} /> {sql ? "Скрыть" : "Показать"} SQL (только чтение) · таблицы: {a.tables?.join(", ")}
              </button>
              {sql && <pre className="scroll-thin mt-2 max-h-72 overflow-auto rounded-xl bg-sunken p-3 font-mono text-[11.5px] whitespace-pre-wrap text-ink-2">{a.sql}</pre>}
            </div>
          )}
        </div>
      )}
      {a.supported && a.supported.length > 0 && (
        <details className="text-[12.5px] text-ink-2">
          <summary className="cursor-pointer text-ink-3">Поддерживаемые запросы ({a.supported.length})</summary>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
            {a.supported.map((x) => (
              <li key={x.description}>
                {x.description} — <span className="text-ink-3">«{x.example}»</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {a.suggestions && (
        <div className="flex flex-wrap gap-1.5">
          {a.suggestions.map((s) => (
            <span key={s} className="rounded-full border border-line px-2.5 py-1 text-[12px] text-ink-2">
              {s}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export default function AssistantPage() {
  const status = useApi<Status>("/api/ai/status").data;
  const history = useApi<{ question: string; status: string; at: string; rows: number | null }[]>("/api/ai/history");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs, busy]);
  const ask = async (text: string) => {
    const t = text.trim();
    if (!t || busy) return;
    setQ("");
    setMsgs((m) => [...m, { role: "user", text: t }]);
    setBusy(true);
    try {
      const a = await api<Answer>("/api/ai/query", { body: { question: t } });
      setMsgs((m) => [...m, { role: "assistant", answer: a }]);
      history.reload();
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", error: (e as ApiError).message }]);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="anim-fade-up grid gap-5 xl:grid-cols-[1fr_300px]">
      <div className="card flex min-h-[calc(100vh-150px)] flex-col overflow-hidden">
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <span className="flex size-8 items-center justify-center rounded-xl bg-accent-soft text-accent">
              <Sparkles size={16} />
            </span>
            <div>
              <div className="text-[14.5px] font-semibold">LactoCore Insight</div>
              <div className="text-[12px] text-ink-3">Вопросы к базе учёта на русском языке · только чтение</div>
            </div>
          </div>
          {status && <Pill tone={status.llm_enabled ? "accent" : "neutral"}>{status.llm_enabled ? `${status.provider} · ${status.model}` : "Режим правил (без внешней LLM)"}</Pill>}
        </div>
        <div className="scroll-thin flex-1 space-y-6 overflow-y-auto px-5 py-6">
          {msgs.length === 0 && (
            <div className="mx-auto max-w-2xl py-6 text-center">
              <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                <Sparkles size={22} />
              </div>
              <h2 className="text-[19px] font-semibold tracking-tight">Спросите о стаде</h2>
              <p className="mx-auto mt-1.5 max-w-md text-[13.5px] text-ink-2">
                Ассистент выбирает один из проверенных запросов, выполняет его только на чтение с учётом ваших прав и показывает, какие данные, правило или модель использованы. Прогнозы показываются только из развёрнутых проверенных ML-моделей; диагнозов ассистент не ставит.
              </p>
              <div className="mt-6 grid gap-2 text-left sm:grid-cols-2">
                {status?.suggestions.slice(0, 8).map((s) => (
                  <button key={s} onClick={() => ask(s)} className="rounded-[14px] border border-line bg-surface px-3.5 py-2.5 text-[13px] text-ink-2 transition-all hover:border-line-strong hover:text-ink hover:shadow-md">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {msgs.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className="flex justify-end">
                <div className="max-w-[80%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-[14px] text-accent-ink">{m.text}</div>
              </div>
            ) : (
              <div key={i} className="flex gap-3">
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
                  <Sparkles size={14} />
                </span>
                {m.answer ? <Result a={m.answer} /> : <div className="text-[13.5px] text-crit">{m.error}</div>}
              </div>
            ),
          )}
          {busy && (
            <div className="flex items-center gap-3 text-[13px] text-ink-3">
              <Loader2 size={16} className="animate-spin" /> Разбираю вопрос и выполняю запрос…
            </div>
          )}
          <div ref={end} />
        </div>
        <form
          className="border-t border-line p-3"
          onSubmit={(e) => {
            e.preventDefault();
            ask(q);
          }}
        >
          <div className="flex items-end gap-2 rounded-[16px] border border-line-strong bg-surface p-1.5 focus-within:border-accent focus-within:shadow-[0_0_0_3px_var(--accent-soft)]">
            <textarea
              rows={1}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  ask(q);
                }
              }}
              placeholder="Например: какие коровы имеют высокий СОМК в последних измерениях?"
              className="max-h-32 min-h-[38px] flex-1 resize-none bg-transparent px-2.5 py-2 text-[14px] outline-none placeholder:text-ink-3"
              maxLength={500}
              aria-label="Вопрос"
            />
            <button className="btn btn-primary btn-icon" disabled={!q.trim() || busy} aria-label="Отправить">
              <ArrowUp size={17} />
            </button>
          </div>
        </form>
      </div>
      <aside className="space-y-4">
        <div className="card card-pad">
          <h3 className="section-title">Доступные запросы</h3>
          <ul className="mt-3 space-y-1.5 text-[12.5px]">
            {status?.intents.map((i) => (
              <li key={i.name} className={cx("flex items-start gap-2", !i.allowed && "text-ink-3")}>
                {i.allowed ? <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-accent" /> : <Lock size={11} className="mt-1 shrink-0" />}
                <button disabled={!i.allowed} onClick={() => ask(i.examples[0])} className="text-left enabled:hover:text-accent">
                  {i.description}
                </button>
              </li>
            ))}
          </ul>
        </div>
        <div className="card card-pad">
          <h3 className="section-title">История запросов</h3>
          <ul className="mt-3 space-y-2 text-[12.5px]">
            {history.data?.length === 0 && <li className="text-ink-3">Пока пусто</li>}
            {history.data?.slice(0, 10).map((h, i) => (
              <li key={i}>
                <button onClick={() => ask(h.question)} className="line-clamp-2 text-left text-ink-2 hover:text-ink">
                  {h.question}
                </button>
                <div className="text-[11px] text-ink-3">
                  {fmtDateTime(h.at)} · {h.status === "ok" ? `${h.rows ?? 0} строк` : h.status === "forbidden" ? "нет доступа" : "не распознан"}
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div className="card card-pad text-[12.5px] text-ink-2">
          <h3 className="section-title mb-2">Как обеспечивается безопасность</h3>
          <ul className="list-disc space-y-1 pl-4">
            <li>Модель только выбирает запрос из закрытого каталога и параметры — SQL она не пишет.</li>
            <li>Параметры проверяются; запрос выполняется в транзакции READ ONLY с тайм-аутом и лимитом строк.</li>
            <li>Права роли применяются так же, как в интерфейсе.</li>
            <li>Пароли, пользователи и журнал аудита недоступны ассистенту.</li>
          </ul>
        </div>
      </aside>
    </div>
  );
}
