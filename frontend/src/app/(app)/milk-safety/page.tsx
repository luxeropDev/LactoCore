"use client";

import { Info, Plus, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { RestrictionDialog } from "@/components/forms/EventForms";
import { Pill } from "@/components/ui/Badges";
import { Dialog, Field } from "@/components/ui/Dialog";
import { Empty, ErrorState, PageHeader, Seg, Skeleton, Stat } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtDateTime, todayISO } from "@/lib/format";
import type { Restriction } from "@/lib/types";

function Inner() {
  const { can } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const [status, setStatus] = useState<"active" | "closed" | "all">("active");
  const { data, error, reload } = useApi<{ items: Restriction[]; counts: { active: number; expired_open: number; ending_soon: number } }>(`/api/milk-safety?status=${status}`, { keepPrevious: true });
  const [create, setCreate] = useState(sp.get("new") === "1");
  const [act, setAct] = useState<Restriction | null>(null);
  const canWrite = can("restrictions:write");
  if (error) return <ErrorState error={error} retry={reload} />;
  return (
    <div className="anim-fade-up">
      <PageHeader
        title="Безопасность молока"
        description="Подтверждённые ветврачом ограничения на сдачу молока после лечения. Срок никогда не рассчитывается автоматически по диагнозу или неуказанному препарату — только по инструкции к применённому препарату."
        actions={
          <>
            <Link href="/milk-safety/today" className="btn btn-contrast">
              Список на сегодня
            </Link>
            {canWrite && (
              <button className="btn btn-primary" onClick={() => setCreate(true)}>
                <Plus size={15} /> Ограничение
              </button>
            )}
          </>
        }
      />
      <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Stat label="Действующие ограничения" value={data?.counts.active ?? "—"} tone={data?.counts.active ? "warn" : undefined} icon={<ShieldAlert size={15} />} hint="молоко не направлять в общий сбор" />
        <Stat label="Заканчиваются в течение 2 дней" value={data?.counts.ending_soon ?? "—"} hint="требуется решение ветврача о снятии" />
        <Stat label="Истёкшие, не закрыты" value={data?.counts.expired_open ?? "—"} tone={data?.counts.expired_open ? "crit" : undefined} hint="срок прошёл, снятие не подтверждено" />
      </div>
      <div className="mb-3 flex items-center justify-between">
        <Seg value={status} onChange={setStatus} options={[{ value: "active", label: "Действующие" }, { value: "closed", label: "Закрытые" }, { value: "all", label: "Все" }]} />
      </div>
      {!data ? (
        <Skeleton className="h-60" />
      ) : data.items.length === 0 ? (
        <div className="card">
          <Empty icon={<ShieldCheck size={20} />} title={status === "active" ? "Действующих ограничений нет" : "Записей нет"} text="Все дойные животные допущены к общему сбору молока по данным учёта." />
        </div>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {data.items.map((r) => {
            const live = r.effective_status === "active";
            return (
              <article key={r.id} className={cx("card overflow-hidden", live && "border-warn/40")}>
                <div className={cx("flex items-center justify-between gap-3 px-5 py-3", live ? "bg-warn-soft" : "bg-surface-2")}>
                  <div className="flex items-center gap-2.5">
                    <ShieldAlert size={17} className={live ? "text-warn" : "text-ink-3"} />
                    {r.animal && (
                      <Link href={`/animals/${r.animal.id}`} className="font-semibold hover:underline">
                        № {r.animal.inventory_number} · {r.animal.name || "без клички"}
                      </Link>
                    )}
                    <span className="text-[12.5px] text-ink-2">{r.animal?.group}</span>
                  </div>
                  <Pill tone={live ? "warn" : r.effective_status === "expired" ? "crit" : "neutral"} dot>
                    {live ? (r.days_left != null ? `ещё ${r.days_left} дн.` : "срок не подтверждён") : r.effective_status === "expired" ? "срок истёк" : r.status === "lifted" ? "снято" : "отменено"}
                  </Pill>
                </div>
                <div className="grid grid-cols-2 gap-x-6 gap-y-2 px-5 py-4 text-[13px]">
                  <div>
                    <div className="text-[11.5px] text-ink-3">Препарат</div>
                    <div className="font-medium">{r.medication}</div>
                  </div>
                  <div>
                    <div className="text-[11.5px] text-ink-3">Период</div>
                    <div className="tnum font-medium">
                      {fmtDate(r.start_date)} – {r.end_date ? fmtDate(r.end_date) : "до решения ветврача"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11.5px] text-ink-3">Установил</div>
                    <div>{r.created_by}</div>
                  </div>
                  <div>
                    <div className="text-[11.5px] text-ink-3">{r.closed_by ? "Закрыл" : "Ветеринарная запись"}</div>
                    <div>{r.closed_by ? `${r.closed_by}, ${fmtDateTime(r.closed_at)}` : r.vet_record_id ? `#${r.vet_record_id}` : "—"}</div>
                  </div>
                  <div className="col-span-2">
                    <div className="text-[11.5px] text-ink-3">Основание</div>
                    <div className="text-ink-2">{r.basis}</div>
                  </div>
                  {r.history.length > 1 && (
                    <details className="col-span-2 text-[12px] text-ink-3">
                      <summary className="cursor-pointer">История ({r.history.length})</summary>
                      <ul className="mt-1 space-y-0.5">
                        {r.history.map((h, i) => (
                          <li key={i}>
                            {fmtDateTime(h.at)} · {h.by}: {h.action}
                            {h.end_date ? ` (до ${fmtDate(h.end_date)})` : ""}
                            {h.note ? ` — ${h.note}` : ""}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
                {canWrite && r.status === "active" && (
                  <div className="flex justify-end gap-2 border-t border-line px-5 py-2.5">
                    <button className="btn btn-secondary btn-sm" onClick={() => setAct(r)}>
                      Изменить / снять
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
      {!canWrite && (
        <p className="mt-4 flex items-center gap-2 text-[12.5px] text-ink-3">
          <Info size={14} /> Устанавливать и снимать ограничения может только ветврач.
        </p>
      )}
      <RestrictionDialog
        open={create}
        onClose={() => {
          setCreate(false);
          if (sp.get("new")) router.replace("/milk-safety");
        }}
        onSaved={reload}
      />
      <ActionDialog r={act} onClose={() => setAct(null)} onDone={reload} />
    </div>
  );
}

function ActionDialog({ r, onClose, onDone }: { r: Restriction | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [action, setAction] = useState<"lift" | "extend" | "cancel">("lift");
  const [note, setNote] = useState("");
  const [end, setEnd] = useState(todayISO());
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    if (note.trim().length < 2) return setErr("Укажите комментарий");
    try {
      await api(`/api/milk-safety/${r!.id}/action`, { body: { action, note, end_date: action === "extend" ? end : null } });
      toast({ kind: "success", title: action === "lift" ? "Ограничение снято" : action === "extend" ? "Срок изменён" : "Ограничение отменено" });
      invalidate("/api/milk-safety");
      onClose();
      onDone();
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  return (
    <Dialog
      open={!!r}
      onClose={onClose}
      title="Решение по ограничению"
      description={r ? `${r.medication} · с ${fmtDate(r.start_date)}` : undefined}
      width={480}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" onClick={submit}>
            Подтвердить
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <Seg value={action} onChange={setAction} options={[{ value: "lift", label: "Снять" }, { value: "extend", label: "Изменить срок" }, { value: "cancel", label: "Отменить (ошибка)" }]} />
        {action === "extend" && (
          <Field label="Новая дата окончания">
            <input type="date" className="input" value={end} onChange={(e) => setEnd(e.target.value)} />
          </Field>
        )}
        <Field label="Комментарий *" hint={action === "lift" ? "Например: срок выведения истёк, проба молока отрицательная" : undefined}>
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
