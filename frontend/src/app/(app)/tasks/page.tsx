"use client";

import { CalendarClock, CheckCircle2, ChevronRight, ShieldAlert, Sparkles, Stethoscope, Baby, Moon, ClipboardCheck } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { Dialog, Field } from "@/components/ui/Dialog";
import { Empty, ErrorState, PageHeader, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { cx, fmtDate } from "@/lib/format";
import type { AnimalBrief } from "@/lib/types";
import { useI18n, msg } from "@/i18n";

type Task = {
  key: string;
  kind: string;
  title: string;
  reason: string;
  rule: string;
  due_date: string | null;
  priority: "critical" | "high" | "medium" | "low";
  roles: string[];
  animal: AnimalBrief | null;
  action: { label: string; href: string };
  source: string;
};
type Resp = { reference_date: string; is_demo_reference: boolean; horizon: string; items: Task[]; total: number; by_kind: Record<string, number>; done_today: number };

const KIND: Record<string, { label: string; icon: React.ReactNode }> = {
  milk_restriction: { label: msg("Молоко: ограничения"), icon: <ShieldAlert size={15} /> },
  milk_restriction_review: { label: msg("Снятие ограничений"), icon: <ShieldAlert size={15} /> },
  pregnancy_check: { label: msg("УЗИ на стельность"), icon: <Stethoscope size={15} /> },
  expected_calving: { label: msg("Ожидаемые отёлы"), icon: <Baby size={15} /> },
  dry_off: { label: msg("Запуск в сухостой"), icon: <Moon size={15} /> },
  ml_review: { label: msg("Сигналы моделей"), icon: <Sparkles size={15} /> },
  quality_review: { label: msg("Качество данных"), icon: <ClipboardCheck size={15} /> },
};
const PR_TONE = { critical: "crit", high: "warn", medium: "info", low: "neutral" } as const;
const PR_LABEL = { critical: msg("Сейчас"), high: msg("Высокий"), medium: msg("Обычный"), low: msg("Низкий") };

export default function TasksPage() {
  const { t } = useI18n();
  const { data, error, reload } = useApi<Resp>("/api/tasks/today", { keepPrevious: true });
  const [kind, setKind] = useState<string>("");
  const [mark, setMark] = useState<Task | null>(null);
  const items = useMemo(() => (data?.items || []).filter((t) => !kind || t.kind === kind), [data, kind]);
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="anim-fade-up">
      <PageHeader
        title={t("Задачи на сегодня")}
        description={t("Что сделать, с какими животными и почему. Каждая задача рассчитана из записанных фактов и закрывается действием (например, внесением результата УЗИ).")}
      />
      {data?.is_demo_reference && (
        <div className="mb-4 rounded-xl bg-warn-soft px-4 py-2.5 text-[13px] text-warn">
          {t("Демо-данные заканчиваются {reference_date} — задачи рассчитаны на эту дату, а не на сегодняшнюю.", { reference_date: fmtDate(data.reference_date) })}
        </div>
      )}
      <div className="mb-4 flex flex-wrap gap-2">
        <button className={cx("btn btn-sm", !kind ? "btn-contrast" : "btn-secondary")} onClick={() => setKind("")}>
          {t("Все")}{" "}{data ? <span className="tnum opacity-70">{data.total}</span> : null}
        </button>
        {data &&
          Object.entries(data.by_kind).map(([k, n]) => (
            <button key={k} className={cx("btn btn-sm", kind === k ? "btn-contrast" : "btn-secondary")} onClick={() => setKind(k)}>
              {KIND[k]?.icon} {KIND[k] ? t(KIND[k].label) : k} <span className="tnum opacity-70">{n}</span>
            </button>
          ))}
      </div>
      {!data ? (
        <Skeleton className="h-72" />
      ) : items.length === 0 ? (
        <div className="card">
          <Empty icon={<CheckCircle2 size={20} />} title={t("Задач нет")} text={t("По записанным данным на сегодня действий не требуется.")} />
        </div>
      ) : (
        <ul className="card divide-y divide-line-soft overflow-hidden">
          {items.map((task) => (
            <li key={task.key} className="flex flex-col gap-2 px-4 py-3.5 sm:flex-row sm:items-center sm:gap-4 sm:px-5">
              <div className="flex min-w-0 flex-1 items-start gap-3">
                <span className={cx("mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-xl", task.priority === "critical" ? "bg-crit-soft text-crit" : task.priority === "high" ? "bg-warn-soft text-warn" : "bg-fill text-ink-2")}>
                  {KIND[task.kind]?.icon || <CalendarClock size={15} />}
                </span>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[14px] font-semibold">{task.title}</span>
                    <Pill tone={PR_TONE[task.priority]} dot>
                      {t(PR_LABEL[task.priority])}
                    </Pill>
                    {task.due_date && <span className="tnum text-[12.5px] text-ink-3">{t("срок {due_date}", { due_date: fmtDate(task.due_date) })}</span>}
                  </div>
                  {task.animal && (
                    <Link href={`/animals/${task.animal.id}`} className="tnum text-[13px] font-medium hover:underline">
                      № {task.animal.inventory_number || "—"} · {task.animal.name || t("без клички")} <span className="text-ink-3">· {task.animal.group || t("без группы")}</span>
                    </Link>
                  )}
                  <div className="mt-0.5 text-[12.5px] leading-relaxed text-ink-2">{task.reason}</div>
                  <div className="text-[11.5px] text-ink-3">{t("Правило: {rule}", { rule: task.rule })}</div>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2 pl-11 sm:pl-0">
                {!task.key.startsWith("restriction:") && (
                  <button className="btn btn-ghost btn-sm" onClick={() => setMark(task)}>
                    {t("Отметить")}
                  </button>
                )}
                <Link href={task.action.href} className="btn btn-secondary btn-sm">
                  {task.action.label} <ChevronRight size={14} />
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
      <MarkDialog task={mark} onClose={() => setMark(null)} onDone={reload} />
    </div>
  );
}

function MarkDialog({ task, onClose, onDone }: { task: Task | null; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [status, setStatus] = useState<"done" | "dismissed">("done");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    if (!task) return;
    setBusy(true);
    setErr(null);
    try {
      await api("/api/tasks/mark", { body: { key: task.key, status, note: note || null } });
      toast({ kind: "success", title: status === "done" ? t("Задача выполнена") : t("Задача скрыта") });
      onClose();
      setNote("");
      onDone();
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={!!task}
      onClose={onClose}
      title={t("Отметить задачу")}
      description={task?.title}
      footer={
        <>
          <button className="btn btn-secondary" onClick={onClose}>
            {t("Отмена")}
          </button>
          <button className="btn btn-primary" disabled={busy} onClick={submit}>
            {t("Сохранить")}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="seg">
          <button aria-pressed={status === "done"} onClick={() => setStatus("done")}>
            {t("Выполнено")}
          </button>
          <button aria-pressed={status === "dismissed"} onClick={() => setStatus("dismissed")}>
            {t("Неактуально")}
          </button>
        </div>
        <Field label={status === "dismissed" ? t("Причина *") : t("Комментарий")} hint={t("Лучше закрывать задачу действием — например, внести результат УЗИ.")}>
          <textarea className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {err && <div className="rounded-xl bg-crit-soft px-3 py-2 text-[13px] text-crit">{err}</div>}
      </div>
    </Dialog>
  );
}
