"use client";

import { Check, ChevronDown, Code2, Copy, Cpu, Globe, Info, Lock, Route } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { cx, fmtDate, fmtNum } from "@/lib/format";
import { Blocks } from "./Blocks";
import { Markdown } from "./Markdown";
import { type Answer, BASIS_LABEL } from "./types";

const STATUS_NOTE: Record<string, string> = {
  forbidden: "Нет доступа",
  refused_action: "Только чтение",
  not_understood: "Не распознано",
  clarify: "Нужно уточнение",
  no_model: "Модель недоступна",
  no_data: "Нет данных",
  invalid_plan: "Запрос отклонён проверкой",
  timeout: "Превышено время",
  db_error: "Ошибка базы",
  error: "Ошибка",
  not_found: "Не найдено",
};

function Details({ a }: { a: Answer }) {
  const [open, setOpen] = useState(false);
  const ents = a.nlu.entities || {};
  const entList = Object.entries(ents).filter(([, v]) => v !== null && v !== undefined && !(Array.isArray(v) && !v.length));
  return (
    <div className="text-[12.5px] text-ink-3">
      <button className="inline-flex items-center gap-1.5 hover:text-ink" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Route size={13} /> Как получен ответ
        <ChevronDown size={13} className={cx("transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="mt-2 space-y-2 rounded-xl bg-sunken p-3 text-ink-2">
          <div>
            <span className="text-ink-3">Разбор вопроса:</span> {a.nlu.skill_title || "—"}
            {a.nlu.confidence != null && ` · уверенность ${fmtNum(a.nlu.confidence * 100, 0)}%`}
            {a.nlu.legacy_rule && ` · правило «${a.nlu.legacy_rule}»`}
          </div>
          {a.nlu.alternatives && a.nlu.alternatives.length > 0 && (
            <div>
              <span className="text-ink-3">Альтернативы:</span> {a.nlu.alternatives.map((x) => `${x.skill} ${fmtNum(x.score * 100, 0)}%`).join(", ")}
            </div>
          )}
          {entList.length > 0 && (
            <div>
              <span className="text-ink-3">Сущности:</span>{" "}
              {entList
                .map(([k, v]) => `${k} = ${typeof v === "object" && v && "label" in (v as object) ? (v as { label: string }).label : JSON.stringify(v)}`)
                .join("; ")}
            </div>
          )}
          {a.context.used && <div><span className="text-ink-3">Контекст диалога:</span> {a.context.notes.join("; ")}</div>}
          <div>
            <span className="text-ink-3">Источники:</span> {a.sources.tables.join(", ") || "—"} · данные на {fmtDate(a.sources.data_as_of)} · {a.sources.data_origin}
          </div>
          {a.methodology && <div><span className="text-ink-3">Методика:</span> {a.methodology}</div>}
          {a.mode.notes.length > 0 && <div><span className="text-ink-3">Провайдер:</span> {a.mode.notes.join("; ")}</div>}
          {a.plan.length > 0 && (
            <details>
              <summary className="cursor-pointer text-ink-3">План запроса ({a.plan.length})</summary>
              <pre className="scroll-thin mt-1 max-h-64 overflow-auto font-mono text-[11px] whitespace-pre-wrap">{JSON.stringify(a.plan, null, 1)}</pre>
            </details>
          )}
          {a.sql && a.sql.length > 0 && (
            <details>
              <summary className="cursor-pointer text-ink-3">
                <Code2 size={12} className="mr-1 inline" />SQL (только чтение, {a.sql.length})
              </summary>
              <pre className="scroll-thin mt-1 max-h-64 overflow-auto font-mono text-[11px] whitespace-pre-wrap">{a.sql.join("\n\n")}</pre>
            </details>
          )}
          <div className="text-ink-3">Время: {a.duration_ms} мс · движок: {a.engine}</div>
        </div>
      )}
    </div>
  );
}

export function AssistantMessage({ a, onAsk }: { a: Answer; onAsk: (q: string, skill?: string) => void }) {
  const [copied, setCopied] = useState(false);
  const external = a.mode.used !== "local";
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(a.text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable (insecure context) — nothing to do */
    }
  };
  return (
    <div className="w-full max-w-[920px] min-w-0 space-y-3">
      <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
        <Pill tone={external ? "warn" : "neutral"} title={external ? "Текст обработан внешней моделью; данные получены локально" : "Ответ сформирован на сервере фермы"}>
          {external ? <Globe size={11} className="mr-1 inline" /> : <Cpu size={11} className="mr-1 inline" />}
          {external ? `Локально + ${a.mode.provider_model}` : "Локально"}
        </Pill>
        {a.status === "ok" && a.basis !== "none" && <Pill tone={BASIS_LABEL[a.basis].tone}>{BASIS_LABEL[a.basis].label}</Pill>}
        {a.status !== "ok" && STATUS_NOTE[a.status] && (
          <Pill tone={a.status === "forbidden" || a.status === "refused_action" ? "warn" : "neutral"}>
            {(a.status === "forbidden" || a.status === "refused_action") && <Lock size={11} className="mr-1 inline" />}
            {STATUS_NOTE[a.status]}
          </Pill>
        )}
        {a.context.used && <Pill tone="info">с учётом контекста</Pill>}
        {a.period && <span className="text-ink-3">· {a.period}</span>}
        <button className="btn btn-ghost btn-sm ml-auto" onClick={copy} aria-label="Копировать ответ">
          {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Скопировано" : "Копировать"}
        </button>
      </div>
      <Markdown text={a.text} hideTables={a.blocks.some((b) => b.type === "table")} />
      <Blocks a={a} onAsk={onAsk} />
      {a.links && a.links.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {a.links.map((l) => (
            <Link key={l.href} href={l.href} className="btn btn-secondary btn-sm">
              {l.label} →
            </Link>
          ))}
        </div>
      )}
      {a.suggestions.length > 0 && (
        <div className="flex flex-wrap gap-1.5" aria-label="Следующие вопросы">
          {a.suggestions.map((s) => (
            <button key={s} onClick={() => onAsk(s)} className="rounded-full border border-line px-2.5 py-1 text-[12px] text-ink-2 transition-colors hover:border-line-strong hover:text-ink">
              {s}
            </button>
          ))}
        </div>
      )}
      {a.status !== "refused_action" && <Details a={a} />}
      {a.mode.notes.length > 0 && !external && (
        <div className="flex gap-1.5 text-[12px] text-ink-3">
          <Info size={13} className="mt-0.5 shrink-0" /> {a.mode.notes.join("; ")}
        </div>
      )}
    </div>
  );
}
