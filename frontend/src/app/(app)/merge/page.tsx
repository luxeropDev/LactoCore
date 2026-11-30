"use client";

import { AlertTriangle, ArrowRight, GitMerge, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Pill, SeverityPill } from "@/components/ui/Badges";
import { Field } from "@/components/ui/Dialog";
import { Empty, ErrorState, PageHeader, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { cx, fmtDateTime } from "@/lib/format";
import type { AnimalBrief } from "@/lib/types";
import { msgMap, tData, useI18n } from "@/i18n";

type Side = AnimalBrief & { counts: Record<string, number> };
type Preview = {
  source: Side;
  target: Side;
  differences: { field: string; source: string | number | null; target: string | number | null; default: "source" | "target" }[];
  conflicts: { code: string; severity: string; message: string }[];
  labels: Record<string, string>;
  requires_acknowledgement: boolean;
  blocking: boolean;
};
type Candidate = { anomaly_id: number; code: string; title: string; description: string; severity: string; animals: AnimalBrief[] };
type MergeRec = { id: number; source_id: number; target_id: number; status: string; moved: Record<string, number>; note: string; user: string; created_at: string; undone_at: string | null };

const FIELD: Record<string, string> = msgMap({
  inzh: "ИНЖ", inventory_number: "Инв. №", name: "Кличка", sex: "Пол", breed_id: "Порода (код)", birth_date: "Дата рождения", mother_id: "Мать (ID)",
  father_bull_id: "Отец (ID быка)", origin_type: "Происхождение", arrival_date: "Поступление", current_group_id: "Группа (ID)", status: "Статус",
  departure_date: "Выбытие", notes: "Примечание",
});

function Inner() {
  const { t } = useI18n();
  const sp = useSearchParams();
  const source = sp.get("source");
  const target = sp.get("target");
  return (
    <div className="anim-fade-up">
      <PageHeader
        title={t("Объединение дублей")}
        description={t("Две записи одного животного объединяются только вручную: вы сравниваете их, выбираете основную запись и значения полей. Все события переносятся, дубликат остаётся в базе с пометкой «объединена», объединение можно отменить.")}
      />
      {source && target ? <Compare source={source} target={target} /> : <Candidates />}
      <History />
    </div>
  );
}

function Candidates() {
  const { t } = useI18n();
  const router = useRouter();
  const { data, error, reload } = useApi<{ items: Candidate[] }>("/api/merges/candidates");
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-40" />;
  if (!data.items.length)
    return (
      <div className="card">
        <Empty icon={<GitMerge size={20} />} title={t("Кандидатов нет")} text={t("Кандидаты появляются из замечаний «Возможный дубликат» и «Один ИНЖ у нескольких животных» в Центре качества.")} />
      </div>
    );
  return (
    <div className="space-y-3">
      {data.items.map((c) => (
        <section key={c.anomaly_id} className="card card-pad">
          <div className="flex flex-wrap items-center gap-2">
            <SeverityPill severity={c.severity} />
            <span className="font-semibold">{c.title}</span>
          </div>
          <div className="mt-1 text-[12.5px] text-ink-2">{c.description}</div>
          <div className="mt-3 text-[12px] text-ink-3">{t("Выберите основную запись (она останется), вторая будет присоединена:")}</div>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {c.animals.map((a) => {
              const other = c.animals.find((x) => x.id !== a.id)!;
              return (
                <button key={a.id} className="rounded-xl border border-line px-3 py-2.5 text-left text-[13px] hover:bg-fill" onClick={() => router.push(`/merge?target=${a.id}&source=${other.id}`)}>
                  <div className="tnum font-medium">
                    № {a.inventory_number || "—"} · {a.name || t("без клички")}
                  </div>
                  <div className="tnum text-[12px] text-ink-3">
                    {a.inzh || t("ИНЖ —")}{" "}{t("· р.")}{" "}{a.birth_date || "—"} · #{a.id}
                  </div>
                  <div className="mt-1 text-[12px] text-accent">{t("Оставить эту запись →")}</div>
                </button>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function AnimalCol({ a, role }: { a: Side; role: string }) {
  const { t } = useI18n();
  return (
    <div className="rounded-2xl border border-line p-4">
      <div className="eyebrow">{role}</div>
      <Link href={`/animals/${a.id}`} className="tnum mt-1 block text-[15px] font-semibold hover:underline">
        № {a.inventory_number || "—"} · {a.name || t("без клички")}
      </Link>
      <div className="tnum text-[12px] text-ink-3">
        #{a.id} · {a.inzh || t("ИНЖ —")}{" "}{t("· р.")}{" "}{a.birth_date || "—"} · {tData(a.status_label)}
      </div>
    </div>
  );
}

function Compare({ source, target }: { source: string; target: string }) {
  const { t } = useI18n();
  const toast = useToast();
  const router = useRouter();
  const { data, error, reload } = useApi<Preview>(`/api/merges/preview?source_id=${source}&target_id=${target}`);
  const [choices, setChoices] = useState<Record<string, "source" | "target">>({});
  const [note, setNote] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<MergeRec | null>(null);
  useEffect(() => {
    if (data) setChoices(Object.fromEntries(data.differences.map((d) => [d.field, d.default])));
  }, [data]);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-80" />;
  const keys = Object.keys(data.labels).filter((k) => data.source.counts[k]);
  const submit = async () => {
    setBusy(true);
    try {
      const r = await api<MergeRec>("/api/merges", { body: { source_id: Number(source), target_id: Number(target), field_choices: choices, note, acknowledge_conflicts: ack } });
      setDone(r);
      invalidate("/api/animals");
      invalidate("/api/merges");
      toast({ kind: "success", title: t("Записи объединены"), text: t("Все события перенесены в основную запись.") });
    } catch (e) {
      toast({ kind: "error", title: t("Объединение не выполнено"), text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  if (done)
    return (
      <div className="card card-pad">
        <div className="text-[15px] font-semibold text-ok">{t("Объединение выполнено (#{id})", { id: done.id })}</div>
        <div className="mt-1 text-[13px] text-ink-2">{t("Перенесено:")}{" "}{Object.entries(done.moved).map(([k, n]) => `${data.labels[k] || k}: ${n}`).join(", ") || "—"}.</div>
        <div className="mt-4 flex gap-2">
          <Link href={`/animals/${target}`} className="btn btn-primary">
            {t("Открыть паспорт")}
          </Link>
          <button className="btn btn-secondary" onClick={() => router.push("/merge")}>
            {t("К списку кандидатов")}
          </button>
        </div>
      </div>
    );
  return (
    <div className="space-y-4">
      <div className="grid items-center gap-3 md:grid-cols-[1fr_auto_1fr]">
        <AnimalCol a={data.source} role={t("Дубликат — будет присоединён")} />
        <ArrowRight className="mx-auto text-ink-3" />
        <AnimalCol a={data.target} role={t("Основная запись — останется")} />
      </div>
      {data.conflicts.length > 0 && (
        <section className={cx("rounded-2xl px-4 py-3", data.blocking ? "bg-crit-soft" : "bg-warn-soft")}>
          <div className={cx("flex items-center gap-2 text-[13px] font-semibold", data.blocking ? "text-crit" : "text-warn")}>
            <AlertTriangle size={15} />{" "}{t("Расхождения ({length})", { length: data.conflicts.length })}
          </div>
          <ul className="mt-1.5 space-y-1 text-[13px]">
            {data.conflicts.map((c) => (
              <li key={c.code} className="flex items-start gap-2">
                <SeverityPill severity={c.severity} compact /> <span className="text-ink">{c.message}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="card overflow-hidden">
        <div className="px-5 pt-4 pb-2 text-[13px] font-semibold">{t("Значения полей основной записи")}</div>
        {data.differences.length === 0 ? (
          <div className="px-5 pb-4 text-[13px] text-ink-3">{t("Поля совпадают.")}</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("Поле")}</th>
                  <th>{t("Дубликат")}</th>
                  <th>{t("Основная")}</th>
                </tr>
              </thead>
              <tbody>
                {data.differences.map((d) => (
                  <tr key={d.field}>
                    <td className="text-ink-2">{FIELD[d.field] || d.field}</td>
                    {(["source", "target"] as const).map((side) => (
                      <td key={side}>
                        <label className="flex items-center gap-2">
                          <input type="radio" name={d.field} className="accent-[var(--accent)]" checked={choices[d.field] === side} onChange={() => setChoices({ ...choices, [d.field]: side })} />
                          <span className={cx("tnum", d[side] == null && "text-ink-3")}>{d[side] == null ? t("пусто") : String(d[side])}</span>
                        </label>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="card card-pad">
        <div className="text-[13px] font-semibold">{t("Будет перенесено из дубликата")}</div>
        <div className="mt-2 flex flex-wrap gap-2">
          {keys.length ? keys.map((k) => <Pill key={k}>{`${data.labels[k]}: ${data.source.counts[k]}`}</Pill>) : <span className="text-[13px] text-ink-3">{t("Событий нет")}</span>}
        </div>
        <Field label={t("Основание *")} hint={t("Что проверено: бирка, паспорт, документы о покупке")} className="mt-4">
          <textarea className="input" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {data.requires_acknowledgement && (
          <label className="mt-3 flex items-start gap-2 text-[13px]">
            <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={ack} onChange={(e) => setAck(e.target.checked)} />{" "}{t("Расхождения проверены, это одно и то же животное")}
          </label>
        )}
        <div className="mt-4 flex gap-2">
          <button className="btn btn-primary" disabled={busy || data.blocking || note.trim().length < 5 || (data.requires_acknowledgement && !ack)} onClick={submit}>
            <GitMerge size={15} />{" "}{t("Объединить")}
          </button>
          <button className="btn btn-secondary" onClick={() => router.push(`/merge?target=${source}&source=${target}`)}>
            {t("Поменять местами")}
          </button>
        </div>
      </section>
    </div>
  );
}

function History() {
  const { t } = useI18n();
  const toast = useToast();
  const { data, reload } = useApi<{ items: MergeRec[] }>("/api/merges");
  if (!data?.items.length) return null;
  const undo = async (m: MergeRec) => {
    const note = window.prompt(t("Причина отмены объединения (не менее 5 символов)"));
    if (!note || note.trim().length < 5) return;
    try {
      await api(`/api/merges/${m.id}/undo`, { body: { note } });
      toast({ kind: "success", title: t("Объединение отменено") });
      invalidate("/api/animals");
      reload();
    } catch (e) {
      toast({ kind: "error", title: t("Не отменено"), text: (e as ApiError).message });
    }
  };
  return (
    <section className="card mt-6 overflow-hidden">
      <div className="px-5 pt-4 pb-2 text-[13px] font-semibold">{t("История объединений")}</div>
      <ul className="divide-y divide-line-soft text-[13px]">
        {data.items.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-3 px-5 py-2.5">
            <span className="tnum">#{m.id}</span>
            <span>
              <Link className="hover:underline" href={`/animals/${m.source_id}`}>
                #{m.source_id}
              </Link>{" "}
              →{" "}
              <Link className="hover:underline" href={`/animals/${m.target_id}`}>
                #{m.target_id}
              </Link>
            </span>
            <span className="truncate text-ink-2">{m.note}</span>
            <span className="text-ink-3">
              {m.user} · {fmtDateTime(m.created_at)}
            </span>
            {m.status === "done" ? (
              <button className="btn btn-ghost btn-sm ml-auto" onClick={() => undo(m)}>
                <RotateCcw size={13} />{" "}{t("Отменить")}
              </button>
            ) : (
              <Pill className="ml-auto">{t("отменено")}</Pill>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function MergePage() {
  return (
    <Suspense fallback={<Skeleton className="h-60" />}>
      <Inner />
    </Suspense>
  );
}
