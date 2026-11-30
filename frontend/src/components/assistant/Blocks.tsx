"use client";

import { ArrowDownRight, ArrowUpRight, Brain, ChevronDown, Download, FileSearch, HelpCircle, Lightbulb } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { BarList, TrendChart } from "@/components/charts/Charts";
import { Pill } from "@/components/ui/Badges";
import { cx, fmtDate, fmtDateTime, fmtNum } from "@/lib/format";
import { type Answer, BASIS_LABEL, type Block, type EvidenceItem, type MetricItem, type ModelMeta } from "./types";
import { useI18n, t, msg } from "@/i18n";

function cell(v: unknown, type?: string | null) {
  if (v === null || v === undefined || v === "") return "—";
  if (type === "date" && typeof v === "string") return fmtDate(v);
  if (typeof v === "number") return fmtNum(v, Number.isInteger(v) ? 0 : Math.abs(v) < 10 ? 2 : 1);
  if (typeof v === "boolean") return v ? t("да") : t("нет");
  return String(v);
}

export function Metrics({ items }: { items: MetricItem[] }) {
  const { t } = useI18n();
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
      {items.map((m) => (
        <div key={m.label} className="rounded-xl border border-line bg-surface px-3 py-2.5" title={m.hint}>
          <div className="truncate text-[11.5px] text-ink-3">{m.label}</div>
          <div className="mt-0.5 flex items-baseline gap-1">
            <span className="tnum text-[18px] font-semibold tracking-tight">{m.display}</span>
            {m.unit && <span className="text-[11.5px] text-ink-3">{m.unit}</span>}
          </div>
          {m.delta_display && (
            <div className={cx("tnum mt-0.5 flex items-center gap-0.5 text-[11.5px]", m.trend === "good" ? "text-ok" : m.trend === "bad" ? "text-crit" : "text-ink-3")}>
              {(m.prev ?? 0) < (m.value ?? 0) ? <ArrowUpRight size={12} /> : <ArrowDownRight size={12} />}
              {m.delta_display}
              {m.delta_pct != null && ` · ${m.delta_pct > 0 ? "+" : ""}${fmtNum(m.delta_pct, 1)}%`}
            </div>
          )}
          {m.basis === "ml" && <div className="mt-0.5 text-[10.5px] text-accent">{t("оценка модели")}</div>}
        </div>
      ))}
    </div>
  );
}

function exportCsv(b: Extract<Block, { type: "table" }>) {
  const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [b.columns.map((c) => esc(c.label)).join(";"), ...b.rows.map((r) => b.columns.map((c) => esc(r[c.key])).join(";"))];
  const url = URL.createObjectURL(new Blob(["" + lines.join("\n")], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `lactocore-${b.title.slice(0, 40).replace(/[^\p{L}\d]+/gu, "-")}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export function TableBlock({ b }: { b: Extract<Block, { type: "table" }> }) {
  const { t } = useI18n();
  const [all, setAll] = useState(false);
  const rows = all ? b.rows : b.rows.slice(0, 10);
  const links = b.rows.length > 0 && "animal_id" in b.rows[0];
  return (
    <div className="card overflow-hidden">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-2">
        <div className="text-[13px] font-medium">{b.title}</div>
        {b.basis && b.basis !== "calc" && <Pill tone={BASIS_LABEL[b.basis].tone}>{t(BASIS_LABEL[b.basis].label)}</Pill>}
      </div>
      <div className="scroll-thin overflow-x-auto">
        <table className="table dense">
          <thead>
            <tr>
              {b.columns.map((c) => (
                <th key={c.key}>{c.label}</th>
              ))}
              {links && <th aria-label={t("Паспорт")} />}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {b.columns.map((c) => (
                  <td key={c.key} className={cx(typeof r[c.key] === "number" && "tnum", "max-w-[320px] truncate")} title={typeof r[c.key] === "string" ? String(r[c.key]) : undefined}>
                    {cell(r[c.key], c.type)}
                  </td>
                ))}
                {links && (
                  <td>
                    {r.animal_id != null && (
                      <Link href={`/animals/${r.animal_id}`} className="text-[12.5px] whitespace-nowrap text-accent hover:underline">
                        {t("Паспорт →")}
                      </Link>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between gap-2 border-t border-line px-3 py-1.5 text-[12px] text-ink-3">
        <span className="tnum">
          {b.rows.length < b.total ? t("показано {length} из {total}", { length: b.rows.length, total: b.total }) : t("{total} строк", { total: b.total })}
          {b.truncated ? t(" · список ограничен") : ""}
        </span>
        <span className="flex gap-1">
          {b.rows.length > 10 && (
            <button className="btn btn-ghost btn-sm" onClick={() => setAll((x) => !x)}>
              {all ? t("Свернуть") : t("Показать все ({length})", { length: b.rows.length })}
            </button>
          )}
          <button className="btn btn-ghost btn-sm" onClick={() => exportCsv(b)}>
            <Download size={13} /> CSV
          </button>
        </span>
      </div>
    </div>
  );
}

export function ChartBlock({ b }: { b: Extract<Block, { type: "chart" }> }) {
  const s = b.series[0];
  if (!s || b.data.length < 2) return null;
  return (
    <div className="card card-pad">
      {b.title && <div className="mb-2 text-[13px] font-medium">{b.title}</div>}
      {b.kind === "line" ? (
        <TrendChart data={b.data} dataKey={s.key} label={s.label} xKey={b.x} height={200} digits={1} />
      ) : (
        <BarList items={b.data.slice(0, 20).map((r) => ({ label: String(r[b.x] ?? "—"), value: Number(r[s.key] ?? 0) }))} unit={s.label.split(",")[1]?.trim()} digits={1} />
      )}
    </div>
  );
}

const STATE: Record<ModelMeta["state"], { label: string; tone: "ok" | "warn" | "neutral" | "crit" }> = {
  deployed: { label: msg("развёрнута"), tone: "ok" },
  failed_gate: { label: msg("не прошла проверку качества"), tone: "warn" },
  not_deployed: { label: msg("не развёрнута"), tone: "neutral" },
  not_trained: { label: msg("не обучена"), tone: "neutral" },
  training: { label: msg("обучается"), tone: "neutral" },
  failed: { label: msg("ошибка обучения"), tone: "crit" },
};

export function ModelCards({ models }: { models: ModelMeta[] }) {
  const { t } = useI18n();
  return (
    <div className="grid gap-2 md:grid-cols-2">
      {models.map((m) => (
        <div key={m.name} className="rounded-xl border border-line bg-surface px-3 py-2.5 text-[12.5px]">
          <div className="flex items-start gap-2">
            <Brain size={15} className="mt-0.5 shrink-0 text-accent" />
            <div className="min-w-0 flex-1">
              <div className="font-medium text-ink">{m.title}</div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                <Pill tone={STATE[m.state].tone}>{t(STATE[m.state].label)}</Pill>
                {m.version != null && <span className="text-ink-3">{t("версия {version}", { version: m.version })}</span>}
                {m.data_origin && m.data_origin !== "real" && <Pill tone="warn">{t("обучена на демо-данных")}</Pill>}
                {m.stale && <Pill tone="warn">{t("прогнозы устарели")}</Pill>}
              </div>
            </div>
          </div>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-ink-2">
            {m.predictions_as_of && (
              <>
                <dt className="text-ink-3">{t("Прогнозы на")}</dt>
                <dd>{t("{predictions_as_of} · {v} шт.", { predictions_as_of: fmtDate(m.predictions_as_of), v: fmtNum(m.predictions ?? 0) })}</dd>
              </>
            )}
            {m.trained_at && (
              <>
                <dt className="text-ink-3">{t("Обучена")}</dt>
                <dd>{fmtDateTime(m.trained_at)}</dd>
              </>
            )}
            {m.metrics && Object.keys(m.metrics).length > 0 && (
              <>
                <dt className="text-ink-3">{t("Качество (тест)")}</dt>
                <dd className="tnum">
                  {Object.entries(m.metrics)
                    .filter(([k]) => k !== "n")
                    .map(([k, v]) => `${k.toUpperCase()} ${fmtNum(v, 3)}`)
                    .join(" · ")}
                </dd>
              </>
            )}
          </dl>
          {m.failed_checks && m.failed_checks.length > 0 && <div className="mt-1.5 text-warn">{t("Не пройдено: {v}", { v: m.failed_checks.join("; ") })}</div>}
          {m.purpose && <div className="mt-1.5 text-ink-3">{t("Назначение: {purpose}", { purpose: m.purpose })}</div>}
        </div>
      ))}
    </div>
  );
}

export function Evidence({ items }: { items: EvidenceItem[] }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-line">
      <button className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12.5px] text-ink-2 hover:text-ink" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <FileSearch size={14} />{" "}{t("Доказательная база ({length})", { length: items.length })}
        <ChevronDown size={14} className={cx("ml-auto transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <ul className="space-y-1.5 border-t border-line px-3 py-2 text-[12.5px]">
          {items.map((e, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <Pill tone={BASIS_LABEL[e.basis]?.tone ?? "neutral"}>{BASIS_LABEL[e.basis] ? t(BASIS_LABEL[e.basis].label) : e.basis}</Pill>
              <span className="text-ink">{e.claim}:</span>
              <span className="tnum font-medium">{e.value}</span>
              {e.comparison && <span className="text-ink-3">{t("(база сравнения: {comparison})", { comparison: e.comparison })}</span>}
              <span className="text-ink-3">
                {[e.period, e.n != null ? `n = ${fmtNum(e.n)}` : null, e.source].filter(Boolean).join(" · ")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Recommendations({ items, onAsk }: { items: { text: string; because?: string; query?: string }[]; onAsk: (q: string) => void }) {
  const { t } = useI18n();
  return (
    <div className="rounded-xl border border-line px-3 py-2.5">
      <div className="mb-1.5 flex items-center gap-1.5 text-[12.5px] font-medium"><Lightbulb size={14} className="text-warn" />{" "}{t("Что проверить")}</div>
      <ul className="space-y-1.5 text-[13px]">
        {items.map((r) => (
          <li key={r.text} className="flex flex-wrap items-baseline gap-x-2">
            <span>{r.text}</span>
            {r.because && <span className="text-[12px] text-ink-3">{t("основание: {because}", { because: r.because })}</span>}
            {r.query && (
              <button className="text-[12px] text-accent hover:underline" onClick={() => onAsk(r.query!)}>
                {t("Спросить →")}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Clarification({ b, onPick }: { b: Extract<Block, { type: "clarification" }>; onPick: (q: string, skill?: string) => void }) {
  if (!b.options.length) return null;
  return (
    <div className="rounded-xl border border-dashed border-line-strong px-3 py-2.5">
      <div className="mb-2 flex items-center gap-1.5 text-[12.5px] text-ink-2"><HelpCircle size={14} /> {b.question}</div>
      <div className="flex flex-wrap gap-1.5">
        {b.options.map((o) => (
          <button key={o.label + (o.skill ?? "")} className="btn btn-secondary btn-sm" onClick={() => onPick(o.query, o.skill)}>
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export function Blocks({ a, onAsk }: { a: Answer; onAsk: (q: string, skill?: string) => void }) {
  return (
    <>
      {a.blocks.map((b, i) => {
        switch (b.type) {
          case "metrics":
            return <Metrics key={i} items={b.items} />;
          case "table":
            return <TableBlock key={i} b={b} />;
          case "chart":
            return <ChartBlock key={i} b={b} />;
          case "ml":
            return <ModelCards key={i} models={b.models} />;
          case "evidence":
            return <Evidence key={i} items={b.items} />;
          case "recommendations":
            return <Recommendations key={i} items={b.items} onAsk={onAsk} />;
          case "clarification":
            return <Clarification key={i} b={b} onPick={onAsk} />;
          default:
            return null;
        }
      })}
    </>
  );
}
