"use client";

import { Check, Link2, Unlink } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Pill, StatusPill } from "@/components/ui/Badges";
import { AnimalPicker } from "@/components/ui/AnimalPicker";
import { Field } from "@/components/ui/Dialog";
import { Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { cx, fmtDate } from "@/lib/format";
import type { AnimalBrief, RegistryRow } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

export const IDENTITY_ENTITIES = ["insemination", "calving", "milk", "vet_record", "vet_event", "movement", "departure"];
export const IDENTITY_CODES = ["UNRESOLVED_REFERENCE", "EVENT_AFTER_DEPARTURE", "EVENT_BEFORE_BIRTH"];

type Candidate = AnimalBrief & {
  lifecycle: { start: string | null; end: string | null };
  on_farm_at_event: boolean | null;
  inventory_periods: { value: string; valid_from: string | null; valid_to: string | null }[];
  match_reasons: string[];
};
type EventInfo = {
  entity_type: string;
  entity_label: string;
  id: number;
  date: string | null;
  inventory_raw: string | null;
  inzh_raw: string | null;
  status: string;
  status_label: string;
  note: string | null;
  source: { sheet: string | null; row: number | null };
  raw: Record<string, unknown> | null;
  animal: AnimalBrief | null;
};

/**
 * Manual identity resolution for one event. Shows the source row exactly as imported and the
 * registry animals that could have carried the identifier, with their lifecycle on the event
 * date. The decision (link / confirm / unlink) requires a note and is written to the audit log.
 */
export function IdentityPanel({ entityType, entityId, onResolved }: { entityType: string; entityId: number; onResolved: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const { data, error } = useApi<{ event: EventInfo; candidates: Candidate[] }>(`/api/identity/${entityType}/${entityId}/candidates`);
  const [choice, setChoice] = useState<number | null>(null);
  const [other, setOther] = useState<RegistryRow | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (error) return <div className="rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{error.message}</div>;
  if (!data) return <Skeleton className="h-40" />;
  const ev = data.event;
  const target = other?.id ?? choice;
  const act = async (action: "link" | "confirm" | "unlink") => {
    setErr(null);
    if (note.trim().length < 3) return setErr(t("Опишите основание решения: что сверено (журнал, бирка, сотрудник)"));
    setBusy(true);
    try {
      await api(`/api/identity/${entityType}/${entityId}/resolve`, { body: { action, animal_id: action === "link" ? target : null, note: note.trim() } });
      toast({ kind: "success", title: action === "unlink" ? t("Связь снята") : action === "confirm" ? t("Связь подтверждена") : t("Событие связано с животным") });
      ["/api/animals", "/api/identity", "/api/anomalies", "/api/herd"].forEach(invalidate);
      onResolved();
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  const rawPairs = Object.entries(ev.raw || {}).filter(([, v]) => v !== null && v !== "");
  return (
    <div className="space-y-4 rounded-[var(--r-lg)] bg-fill p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="section-title">{t("Сопоставление с животным")}</span>
        <Pill tone={ev.status === "ambiguous" ? "warn" : ev.status === "unresolved" ? "crit" : ev.status === "manual" ? "ok" : "info"}>{tData(ev.status_label)}</Pill>
      </div>
      <div className="grid gap-x-6 gap-y-2 text-[13px] sm:grid-cols-2">
        <div>
          <span className="text-ink-3">{t("Событие:")}{" "}</span>
          {t("{entity_label} от {date}", { entity_label: tData(ev.entity_label), date: fmtDate(ev.date) })}
        </div>
        <div>
          <span className="text-ink-3">{t("Источник:")}{" "}</span>
          {ev.source.sheet ? t("«{sheet}», строка {v}", { sheet: ev.source.sheet, v: ev.source.row ?? "—" }) : t("ручной ввод")}
        </div>
        <div>
          <span className="text-ink-3">{t("Инв. № в источнике:")}{" "}</span>
          <span className="tnum font-medium">{ev.inventory_raw || "—"}</span>
          {ev.inzh_raw && <span className="font-mono text-[12px] text-ink-2">{" "}{t("· ИНЖ {inzh_raw}", { inzh_raw: ev.inzh_raw })}</span>}
        </div>
        <div>
          <span className="text-ink-3">{t("Сейчас связано:")}{" "}</span>
          {ev.animal ? (
            <Link href={`/animals/${ev.animal.id}`} className="hover:underline">
              № {ev.animal.inventory_number} · {ev.animal.name || t("без клички")}
            </Link>
          ) : (
            t("ни с кем")
          )}
        </div>
      </div>
      {ev.note && <div className="text-[12.5px] text-ink-2">{t("Пояснение импорта: {note}", { note: ev.note })}</div>}
      {rawPairs.length > 0 && (
        <details className="text-[12px]">
          <summary className="cursor-pointer text-ink-3 hover:text-ink">{t("Исходная строка ({length} значений)", { length: rawPairs.length })}</summary>
          <div className="mt-2 grid gap-x-4 gap-y-1 font-mono text-[11.5px] text-ink-2 sm:grid-cols-2">
            {rawPairs.map(([k, v]) => (
              <div key={k} className="truncate">
                <span className="text-ink-3">{k}:</span> {String(v)}
              </div>
            ))}
          </div>
        </details>
      )}
      <div>
        <div className="mb-2 text-[12.5px] font-medium text-ink-2">
          {t("Кандидаты по идентификатору")}{" "}{data.candidates.length ? `(${data.candidates.length})` : ""}
        </div>
        {data.candidates.length === 0 && <div className="text-[12.5px] text-ink-3">{t("В реестре нет животных с этим инв. № или ИНЖ — выберите животное вручную ниже.")}</div>}
        <ul className="space-y-1.5">
          {data.candidates.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                onClick={() => {
                  setChoice(c.id);
                  setOther(null);
                }}
                className={cx(
                  "flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left transition-colors",
                  choice === c.id && !other ? "bg-accent-soft ring-1 ring-accent/40" : "bg-surface hover:bg-surface-2",
                )}
                aria-pressed={choice === c.id && !other}
              >
                <span className={cx("mt-1 size-2 shrink-0 rounded-full", c.on_farm_at_event ? "bg-ok" : c.on_farm_at_event === false ? "bg-ink-3" : "bg-warn")} />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2 text-[13px]">
                    <span className="tnum font-semibold">№ {c.inventory_number}</span>
                    <span className="text-ink-2">{c.name || t("без клички")}</span>
                    <StatusPill status={c.status} label={tData(c.status_label)} />
                  </span>
                  <span className="mt-0.5 block text-[12px] text-ink-3">
                    {c.inzh || c.inzh_raw || t("ИНЖ не указан")}{" "}{t("· в стаде {start} –", { start: fmtDate(c.lifecycle.start) })}{" "}{c.lifecycle.end ? fmtDate(c.lifecycle.end) : c.status === "active" ? t("сейчас") : t("дата выбытия не указана")}
                  </span>
                  <span className="mt-0.5 block text-[12px] text-ink-2">{c.match_reasons.join(" · ")}</span>
                </span>
                <Link href={`/animals/${c.id}`} onClick={(e) => e.stopPropagation()} className="text-[12px] text-ink-3 hover:text-ink">
                  {t("паспорт")}
                </Link>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <Field label={t("Другое животное")} hint={t("Если ни один кандидат не подходит (например, номер записан с ошибкой)")}>
        <AnimalPicker value={other} onChange={(a) => setOther(a)} activeOnly={false} />
      </Field>
      <Field label={t("Основание решения")} hint={t("Обязательно: сохраняется в событии и журнале аудита")}>
        <textarea className="input" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("Например: сверено с бумажным журналом осеменатора от 01.09.2022")} />
      </Field>
      {err && <div className="rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{err}</div>}
      <div className="flex flex-wrap justify-end gap-2">
        {ev.animal && (
          <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act("unlink")}>
            <Unlink size={14} />{" "}{t("Снять связь")}
          </button>
        )}
        {ev.animal && ev.status !== "manual" && (
          <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => act("confirm")}>
            <Check size={14} />{" "}{t("Подтвердить текущую связь")}
          </button>
        )}
        <button className="btn btn-primary btn-sm" disabled={busy || !target} onClick={() => act("link")}>
          <Link2 size={14} />{" "}{t("Связать с выбранным")}
        </button>
      </div>
    </div>
  );
}
