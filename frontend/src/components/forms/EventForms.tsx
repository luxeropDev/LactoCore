"use client";

import { Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { AnimalPicker } from "@/components/ui/AnimalPicker";
import { Dialog, Field } from "@/components/ui/Dialog";
import { Seg } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { fmtDate, todayISO } from "@/lib/format";
import type { AnimalBrief, Dictionaries, RegistryRow } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

type Base = { open: boolean; onClose: () => void; onSaved?: () => void; animal?: AnimalBrief | null };

function useSubmit(onClose: () => void, onSaved?: () => void) {
  const { t } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const run = async (url: string, body: unknown, success: string, method = "POST") => {
    setBusy(true);
    setServerError(null);
    try {
      const res = await api<{ restriction_warning?: string } | undefined>(url, { method, body });
      toast({ kind: "success", title: success });
      // server-side milk-safety check: the record is saved, but the milk must not go to the bulk tank
      if (res && typeof res === "object" && res.restriction_warning) toast({ kind: "error", title: t("Ограничение на молоко"), text: res.restriction_warning });
      ["/api/animals", "/api/reproduction", "/api/calvings", "/api/productivity", "/api/veterinary", "/api/movements", "/api/departures", "/api/milk-safety", "/api/herd", "/api/anomalies", "/api/veterinary-events"].forEach(invalidate);
      onClose();
      onSaved?.();
    } catch (e) {
      setServerError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, serverError, run, setServerError };
}

function AnimalField({ animal, value, onChange, error, female }: { animal?: AnimalBrief | null; value: RegistryRow | null; onChange: (a: RegistryRow | null) => void; error?: string; female?: boolean }) {
  const { t } = useI18n();
  if (animal)
    return (
      <Field label={t("Животное")}>
        <div className="flex h-9 items-center rounded-[var(--r-md)] border border-line bg-surface-2 px-3 text-[13.5px]">
          <span className="tnum font-medium">№ {animal.inventory_number}</span>
          <span className="ml-1 text-ink-2">· {animal.name || t("без клички")}</span>
        </div>
      </Field>
    );
  return (
    <Field label={t("Животное *")} error={error} hint={female ? t("Только самки со статусом «В стаде»") : t("Только животные со статусом «В стаде»")}>
      <AnimalPicker value={value} onChange={onChange} invalid={!!error} />
    </Field>
  );
}

function ServerError({ text }: { text: string | null }) {
  return text ? <div className="mt-4 rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{text}</div> : null;
}

function Footer({ onClose, onSubmit, busy, label }: { onClose: () => void; onSubmit: () => void; busy: boolean; label?: string }) {
  const { t } = useI18n();
  label ??= t("Сохранить");
  return (
    <>
      <button className="btn btn-ghost" onClick={onClose}>
        {t("Отмена")}
      </button>
      <button className="btn btn-primary" onClick={onSubmit} disabled={busy}>
        {label}
      </button>
    </>
  );
}

const useDicts = () => useApi<Dictionaries>("/api/dictionaries").data;

// --------------------------------------------------------------------------- insemination
type RelationshipCheck = {
  level: "warning" | "notice" | "clear_known" | "insufficient";
  message: string;
  offspring_inbreeding: number;
  paths: { relationship: string; generations_from_cow: number; offspring_inbreeding: number; via: AnimalBrief[] }[];
  examined: string[];
  completeness: { known: number; of: number; share: number | null };
};

export function RelationshipPanel({ check }: { check: RelationshipCheck }) {
  const { t } = useI18n();
  const tone = check.level === "warning" ? "bg-crit-soft text-crit" : check.level === "notice" || check.level === "insufficient" ? "bg-warn-soft text-warn" : "bg-ok-soft text-ok";
  return (
    <div className={`rounded-xl px-3 py-2.5 text-[13px] ${tone}`}>
      <div className="font-medium">{check.message}</div>
      {check.paths.map((p, i) => (
        <div key={i} className="mt-1 text-[12.5px]">
          {t("Цепочка: {v} → бык · F ≈ {v2}%", { v: p.via.map((x) => `№ ${x.inventory_number ?? "—"}${x.name ? ` (${x.name})` : ""}`).join(" → "), v2: (p.offspring_inbreeding * 100).toFixed(2) })}
        </div>
      ))}
      <details className="mt-1 text-[12px] opacity-90">
        <summary className="cursor-pointer">{t("Что проверено · полнота родословной {known}/{of}", { known: check.completeness.known, of: check.completeness.of })}</summary>
        <ul className="mt-1 list-disc pl-4">
          {check.examined.map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

export function InseminationDialog({ open, onClose, onSaved, animal }: Base) {
  const { t } = useI18n();
  const dicts = useDicts();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), bull_id: "", semen_type: t("Обычное"), technician: "", heat_detection: t("визуально"), notes: "" });
  const [err, setErr] = useState<Record<string, string>>({});
  const [check, setCheck] = useState<RelationshipCheck | null>(null);
  const [ack, setAck] = useState(false);
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const animalId = animal?.id ?? a?.id;
  useEffect(() => {
    setCheck(null);
    setAck(false);
    if (!animalId || !f.bull_id) return;
    let live = true;
    api<RelationshipCheck>(`/api/animals/${animalId}/relationship-check`, { query: { bull_id: f.bull_id } })
      .then((c) => live && setCheck(c))
      .catch(() => live && setCheck(null));
    return () => {
      live = false;
    };
  }, [animalId, f.bull_id]);
  const submit = () => {
    const e: Record<string, string> = {};
    if (!animalId) e.animal = t("Выберите животное");
    if (!f.date) e.date = t("Укажите дату");
    if (!f.bull_id) e.bull = t("Выберите быка");
    if (check?.level === "warning" && !ack) e.ack = t("Подтвердите, что видели предупреждение о родстве");
    setErr(e);
    if (Object.keys(e).length) return;
    run("/api/reproduction", { ...f, animal_id: animalId, bull_id: Number(f.bull_id), acknowledge_relationship: ack }, t("Осеменение зарегистрировано"));
  };
  return (
    <Dialog open={open} onClose={onClose} title={t("Осеменение")} footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} />}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} female />
        </div>
        <Field label={t("Дата *")} error={err.date}>
          <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label={t("Бык *")} error={err.bull} hint={t("Родство проверяется по известной родословной коровы")}>
          <select className="input" value={f.bull_id} onChange={(e) => setF({ ...f, bull_id: e.target.value })} aria-invalid={!!err.bull}>
            <option value="">{t("Выберите")}</option>
            {dicts?.bulls.map((b) => (
              <option key={b.id} value={b.id}>
                {tData(b.name)}
              </option>
            ))}
          </select>
        </Field>
        {check && (
          <div className="sm:col-span-2">
            <RelationshipPanel check={check} />
            {check.level === "warning" && (
              <label className="mt-2 flex items-start gap-2 text-[13px]">
                <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                <span>{t("Предупреждение о возможном родстве рассмотрено, осеменение этим быком подтверждаю")}</span>
              </label>
            )}
            {err.ack && <div className="mt-1 text-[12px] text-crit">{err.ack}</div>}
          </div>
        )}
        <Field label={t("Тип семени")}>
          <select className="input" value={f.semen_type} onChange={(e) => setF({ ...f, semen_type: e.target.value })}>
            <option>{t("Обычное")}</option>
            <option>{t("Сексированное")}</option>
          </select>
        </Field>
        <Field label={t("Выявление охоты")}>
          <select className="input" value={f.heat_detection} onChange={(e) => setF({ ...f, heat_detection: e.target.value })}>
            <option>{t("визуально")}</option>
            <option>{t("педометр")}</option>
            <option>{t("синхронизация")}</option>
          </select>
        </Field>
        <Field label={t("Осеменатор")} hint={t("По умолчанию — текущий пользователь")}>
          <input className="input" value={f.technician} onChange={(e) => setF({ ...f, technician: e.target.value })} />
        </Field>
        <Field label={t("Примечание")}>
          <input className="input" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
        </Field>
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

export function UltrasoundDialog({ open, onClose, onSaved, inseminationId, inseminationDate }: Base & { inseminationId: number | null; inseminationDate?: string | null }) {
  const { t } = useI18n();
  const [f, setF] = useState({ exam_date: todayISO(), result: "pregnant" });
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("Результат УЗИ")}
      description={inseminationDate ? t("Осеменение от {date}", { date: fmtDate(inseminationDate) }) : undefined}
      width={460}
      footer={<Footer onClose={onClose} busy={busy} onSubmit={() => run(`/api/reproduction/${inseminationId}/ultrasound`, f, t("Результат УЗИ сохранён"))} />}
    >
      <div className="grid gap-4">
        <Field label={t("Дата УЗИ")}>
          <input type="date" className="input" min={inseminationDate || undefined} max={todayISO()} value={f.exam_date} onChange={(e) => setF({ ...f, exam_date: e.target.value })} />
        </Field>
        <Field label={t("Результат")}>
          <Seg value={f.result} onChange={(v) => setF({ ...f, result: v })} options={[{ value: "pregnant", label: t("Стельная") }, { value: "open", label: t("Яловая") }, { value: "doubtful", label: t("Сомнительно") }]} />
        </Field>
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

// --------------------------------------------------------------------------- calving
type CalfForm = { sex: string; weight_kg: string; inventory_number: string; is_alive: boolean };
export function CalvingDialog({ open, onClose, onSaved, animal }: Base) {
  const { t } = useI18n();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), course: "normal", complications: "", notes: "", register_calves: true, move_to_fresh: true });
  const [calves, setCalves] = useState<CalfForm[]>([{ sex: "F", weight_kg: "", inventory_number: "", is_alive: true }]);
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const submit = () => {
    const e: Record<string, string> = {};
    if (!animal && !a) e.animal = t("Выберите корову");
    calves.forEach((c, i) => {
      if (c.weight_kg && (Number(c.weight_kg) < 5 || Number(c.weight_kg) > 90)) e[`w${i}`] = t("5–90 кг");
    });
    setErr(e);
    if (Object.keys(e).length) return;
    run(
      "/api/calvings",
      {
        ...f,
        complications: f.complications || null,
        animal_id: animal?.id ?? a!.id,
        calves: calves.map((c) => ({ sex: c.sex || null, weight_kg: c.weight_kg ? Number(c.weight_kg) : null, inventory_number: c.inventory_number || null, is_alive: c.is_alive })),
      },
      calves.length > 1 ? t("Отёл (двойня) зарегистрирован") : t("Отёл зарегистрирован"),
    );
  };
  const upd = (i: number, patch: Partial<CalfForm>) => setCalves((cs) => cs.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  return (
    <Dialog open={open} onClose={onClose} title={t("Регистрация отёла")} width={640} description={t("Номер лактации рассчитывается автоматически. Интервал между отёлами проверяется (≥ 300 дней).")} footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} />}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} female />
        </div>
        <Field label={t("Дата отёла *")}>
          <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label={t("Ход отёла")}>
          <select className="input" value={f.course} onChange={(e) => setF({ ...f, course: e.target.value })}>
            <option value="normal">{t("Лёгкий")}</option>
            <option value="assisted">{t("С помощью")}</option>
            <option value="difficult">{t("Тяжёлый")}</option>
            <option value="caesarean">{t("Кесарево сечение")}</option>
          </select>
        </Field>
        <Field label={t("Осложнения")} className="sm:col-span-2">
          <input className="input" value={f.complications} onChange={(e) => setF({ ...f, complications: e.target.value })} placeholder={t("Например: задержание последа")} />
        </Field>
      </div>
      <div className="mt-5">
        <div className="mb-2 flex items-center justify-between">
          <span className="label mb-0">{t("Приплод")}</span>
          {calves.length < 3 && (
            <button className="btn btn-ghost btn-sm" onClick={() => setCalves([...calves, { sex: "F", weight_kg: "", inventory_number: "", is_alive: true }])}>
              <Plus size={14} />{" "}{t("Ещё телёнок (двойня)")}
            </button>
          )}
        </div>
        <div className="space-y-2">
          {calves.map((c, i) => (
            <div key={i} className="grid grid-cols-2 items-end gap-2 rounded-xl border border-line p-3 sm:grid-cols-[auto_1fr_1fr_auto_auto]">
              <Seg value={c.sex} onChange={(v) => upd(i, { sex: v })} options={[{ value: "F", label: t("Тёлочка") }, { value: "M", label: t("Бычок") }]} />
              <Field label={t("Вес, кг")} error={err[`w${i}`]}>
                <input className="input" inputMode="decimal" value={c.weight_kg} onChange={(e) => upd(i, { weight_kg: e.target.value })} />
              </Field>
              <Field label={t("Инв. № телёнка")}>
                <input className="input" value={c.inventory_number} onChange={(e) => upd(i, { inventory_number: e.target.value })} disabled={!c.is_alive} />
              </Field>
              <label className="flex h-9 items-center gap-2 text-[13px]">
                <input type="checkbox" className="accent-[var(--accent)]" checked={c.is_alive} onChange={(e) => upd(i, { is_alive: e.target.checked, inventory_number: e.target.checked ? c.inventory_number : "" })} />{" "}{t("Живой")}
              </label>
              {calves.length > 1 && (
                <button className="btn btn-ghost btn-sm btn-icon" onClick={() => setCalves(calves.filter((_, j) => j !== i))} aria-label={t("Удалить")}>
                  <Trash2 size={14} />
                </button>
              )}
            </div>
          ))}
        </div>
        <div className="mt-3 space-y-1.5 text-[13px] text-ink-2">
          <label className="flex items-center gap-2">
            <input type="checkbox" className="accent-[var(--accent)]" checked={f.register_calves} onChange={(e) => setF({ ...f, register_calves: e.target.checked })} />{" "}{t("Зарегистрировать живых телят с инв. № в реестре")}
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" className="accent-[var(--accent)]" checked={f.move_to_fresh} onChange={(e) => setF({ ...f, move_to_fresh: e.target.checked })} />{" "}{t("Перевести корову в группу «Новотельные»")}
          </label>
        </div>
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

// --------------------------------------------------------------------------- milk
export function MilkDialog({ open, onClose, onSaved, animal }: Base) {
  const { t } = useI18n();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), milk_kg: "", fat_pct: "", protein_pct: "", scc_thousand: "" });
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const ranges: Record<string, [number, number, string]> = { milk_kg: [0, 80, t("0–80 кг")], fat_pct: [1.5, 9, "1,5–9 %"], protein_pct: [1.5, 6.5, "1,5–6,5 %"], scc_thousand: [1, 20000, "1–20 000"] };
  const submit = () => {
    const e: Record<string, string> = {};
    if (!animal && !a) e.animal = t("Выберите корову");
    if (!f.milk_kg) e.milk_kg = t("Укажите удой");
    for (const [k, [lo, hi, label]] of Object.entries(ranges)) {
      const v = (f as Record<string, string>)[k];
      if (v && (Number.isNaN(Number(v.replace(",", "."))) || Number(v.replace(",", ".")) < lo || Number(v.replace(",", ".")) > hi)) e[k] = t("Допустимо {label}", { label });
    }
    setErr(e);
    if (Object.keys(e).length) return;
    const n = (v: string) => (v ? Number(v.replace(",", ".")) : null);
    run("/api/productivity", { animal_id: animal?.id ?? a!.id, date: f.date, milk_kg: n(f.milk_kg), fat_pct: n(f.fat_pct), protein_pct: n(f.protein_pct), scc_thousand: n(f.scc_thousand) }, t("Контрольная дойка сохранена"));
  };
  return (
    <Dialog open={open} onClose={onClose} title={t("Контрольная дойка")} footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} />}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} female />
        </div>
        <Field label={t("Дата *")}>
          <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        {(
          [
            ["milk_kg", t("Удой, кг *")],
            ["fat_pct", t("Жир, %")],
            ["protein_pct", t("Белок, %")],
            ["scc_thousand", t("СОМК, тыс./мл")],
          ] as const
        ).map(([k, l]) => (
          <Field key={k} label={l} error={err[k]}>
            <input className="input tnum" inputMode="decimal" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} aria-invalid={!!err[k]} />
          </Field>
        ))}
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

// --------------------------------------------------------------------------- movement
export function MovementDialog({ open, onClose, onSaved, animal }: Base) {
  const { t } = useI18n();
  const dicts = useDicts();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), to_group_id: "", reason: "" });
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const current = animal?.group ?? a?.group;
  const submit = () => {
    const e: Record<string, string> = {};
    if (!animal && !a) e.animal = t("Выберите животное");
    if (!f.to_group_id) e.group = t("Выберите группу");
    setErr(e);
    if (Object.keys(e).length) return;
    run("/api/movements", { animal_id: animal?.id ?? a!.id, date: f.date, to_group_id: Number(f.to_group_id), reason: f.reason || null }, t("Перевод зарегистрирован"));
  };
  return (
    <Dialog open={open} onClose={onClose} title={t("Перевод в другую группу")} width={500} footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} />}>
      <div className="grid gap-4">
        <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} />
        {current && <div className="text-[13px] text-ink-2">{t("Текущая группа:")}{" "}<span className="font-medium text-ink">{current}</span></div>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("В группу *")} error={err.group}>
            <select className="input" value={f.to_group_id} onChange={(e) => setF({ ...f, to_group_id: e.target.value })}>
              <option value="">{t("Выберите")}</option>
              {dicts?.groups.filter((g) => g.name !== current).map((g) => (
                <option key={g.id} value={g.id}>
                  {tData(g.name)}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("Дата")}>
            <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
          </Field>
        </div>
        <Field label={t("Причина")}>
          <input className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
        </Field>
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

// --------------------------------------------------------------------------- veterinary
type Medication = { id: number; name: string; milk_withdrawal_days: number | null; source: string | null; verified: boolean };

function addDays(iso: string, n: number) {
  const d = new Date(iso + "T00:00:00");
  d.setDate(d.getDate() + n);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export function VetDialog({ open, onClose, onSaved, animal }: Base) {
  const { t } = useI18n();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), diagnosis: "", treatment: "", medication: "", dose: "", duration_days: "", outcome: "", notes: "", move_to_hospital: false });
  // milk decision — part of the same record, saved in one transaction
  const [milk, setMilk] = useState<"set" | "not_required" | "">("");
  const [r, setR] = useState({ mode: "confirmed" as "confirmed" | "open", end_date: "", basis: "", reason: "" });
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const meds = useApi<{ items: Medication[] }>(f.medication.trim().length >= 2 ? `/api/medications?q=${encodeURIComponent(f.medication.trim())}` : null).data?.items;
  const ref = meds?.find((m) => m.name.toLowerCase() === f.medication.trim().toLowerCase());
  const treatmentEnd = f.duration_days ? addDays(f.date, Number(f.duration_days) - 1) : f.date;
  const suggested = ref?.verified && ref.milk_withdrawal_days != null ? addDays(treatmentEnd, ref.milk_withdrawal_days) : null;
  const needDecision = f.medication.trim().length > 0;
  const submit = () => {
    const e: Record<string, string> = {};
    if (!animal && !a) e.animal = t("Выберите животное");
    if (f.diagnosis.trim().length < 2) e.diagnosis = t("Укажите диагноз");
    if (f.duration_days && (Number(f.duration_days) < 1 || Number(f.duration_days) > 120)) e.duration = t("1–120 дней");
    if (needDecision && !milk) e.milk = t("Примите решение по молоку");
    if (milk === "set") {
      if (r.mode === "confirmed" && !r.end_date) e.end_date = t("Укажите подтверждённую дату или выберите «срок неизвестен»");
      if (r.end_date && r.end_date < f.date) e.end_date = t("Раньше даты лечения");
      if (r.basis.trim().length < 5) e.basis = t("Укажите основание (инструкция, номер, срок выведения)");
    }
    if (milk === "not_required" && r.reason.trim().length < 3) e.reason = t("Укажите причину");
    setErr(e);
    if (Object.keys(e).length) return;
    const restriction =
      milk === "set" ? { open_ended: r.mode === "open", end_date: r.mode === "open" ? null : r.end_date, basis: r.basis, medication_id: ref?.id ?? null } : null;
    run(
      "/api/veterinary",
      {
        ...f,
        animal_id: animal?.id ?? a!.id,
        duration_days: f.duration_days ? Number(f.duration_days) : null,
        outcome: f.outcome || null,
        medication: f.medication || null,
        restriction,
        restriction_not_required: milk === "not_required" ? r.reason : null,
      },
      milk === "set" ? t("Лечение и ограничение на молоко сохранены") : t("Ветеринарная запись сохранена"),
    );
  };
  return (
    <Dialog open={open} onClose={onClose} title={t("Ветеринарная запись")} width={640} description={t("Лечение и решение по молоку сохраняются вместе: запись не создаётся наполовину.")} footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} />}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} />
        </div>
        <Field label={t("Дата *")}>
          <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label={t("Диагноз *")} error={err.diagnosis}>
          <input className="input" list="dx-list" value={f.diagnosis} onChange={(e) => setF({ ...f, diagnosis: e.target.value })} aria-invalid={!!err.diagnosis} />
          <datalist id="dx-list">
            {[t("Клинический мастит"), t("Субклинический мастит"), t("Эндометрит"), t("Задержание последа"), t("Кетоз"), t("Хромота (пододерматит)"), t("Язва подошвы"), t("Послеродовой парез")].map((x) => (
              <option key={x} value={x} />
            ))}
          </datalist>
        </Field>
        <Field label={t("Лечение")} className="sm:col-span-2">
          <input className="input" value={f.treatment} onChange={(e) => setF({ ...f, treatment: e.target.value })} />
        </Field>
        <Field label={t("Препарат")} hint={ref ? (ref.verified ? t("В справочнике: выведение {milk_withdrawal_days} дн.", { milk_withdrawal_days: ref.milk_withdrawal_days }) : t("В справочнике, срок выведения не подтверждён")) : undefined}>
          <input className="input" list="med-list" value={f.medication} onChange={(e) => setF({ ...f, medication: e.target.value })} />
          <datalist id="med-list">
            {meds?.map((m) => (
              <option key={m.id} value={m.name} />
            ))}
          </datalist>
        </Field>
        <Field label={t("Доза")}>
          <input className="input" value={f.dose} onChange={(e) => setF({ ...f, dose: e.target.value })} />
        </Field>
        <Field label={t("Курс, дней")} error={err.duration}>
          <input className="input" inputMode="numeric" value={f.duration_days} onChange={(e) => setF({ ...f, duration_days: e.target.value })} />
        </Field>
        <Field label={t("Исход")}>
          <select className="input" value={f.outcome} onChange={(e) => setF({ ...f, outcome: e.target.value })}>
            <option value="">{t("Лечение продолжается")}</option>
            <option>{t("Выздоровление")}</option>
            <option>{t("Улучшение")}</option>
            <option>{t("Хронический процесс")}</option>
          </select>
        </Field>
        <label className="flex items-center gap-2 text-[13px] text-ink-2 sm:col-span-2">
          <input type="checkbox" className="accent-[var(--accent)]" checked={f.move_to_hospital} onChange={(e) => setF({ ...f, move_to_hospital: e.target.checked })} />{" "}{t("Перевести в группу «Госпиталь»")}
        </label>
        {needDecision && (
          <fieldset className="rounded-2xl border border-line bg-surface-2 p-4 sm:col-span-2">
            <legend className="px-1 text-[13px] font-semibold">{t("Молоко после лечения *")}</legend>
            <div className="mb-3 flex flex-wrap gap-2">
              <Seg<"set" | "not_required" | "">
                value={milk}
                onChange={setMilk}
                options={[
                  { value: "set", label: t("Установить ограничение") },
                  { value: "not_required", label: t("Не требуется") },
                ]}
              />
            </div>
            {err.milk && <div className="mb-2 text-[12px] text-crit">{err.milk}</div>}
            {milk === "set" && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label={t("Срок")}>
                  <select className="input" value={r.mode} onChange={(e) => setR({ ...r, mode: e.target.value as "confirmed" | "open" })}>
                    <option value="confirmed">{t("Подтверждён инструкцией")}</option>
                    <option value="open">{t("Срок неизвестен — до снятия ветврачом")}</option>
                  </select>
                </Field>
                {r.mode === "confirmed" && (
                  <Field label={t("Дата окончания *")} error={err.end_date} hint={suggested ? t("По справочнику: {suggested} — проверьте", { suggested }) : t("Система срок не придумывает")}>
                    <div className="flex gap-2">
                      <input type="date" className="input" min={f.date} value={r.end_date} onChange={(e) => setR({ ...r, end_date: e.target.value })} />
                      {suggested && (
                        <button type="button" className="btn btn-secondary btn-sm h-9" onClick={() => setR({ ...r, end_date: suggested, basis: r.basis || `${ref!.name}: ${ref!.source}` })}>
                          {t("Подставить")}
                        </button>
                      )}
                    </div>
                  </Field>
                )}
                <Field label={t("Основание *")} error={err.basis} className="sm:col-span-2" hint={t("Инструкция/наставление, номер регистрации, указанный срок выведения")}>
                  <input className="input" value={r.basis} onChange={(e) => setR({ ...r, basis: e.target.value })} />
                </Field>
              </div>
            )}
            {milk === "not_required" && (
              <Field label={t("Почему не требуется *")} error={err.reason}>
                <input className="input" placeholder={t("Например: наружное средство без срока выведения по инструкции")} value={r.reason} onChange={(e) => setR({ ...r, reason: e.target.value })} />
              </Field>
            )}
          </fieldset>
        )}
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

export function RestrictionDialog({ open, onClose, onSaved, animal, vetRecord }: Base & { vetRecord?: { id: number; medication?: string | null; date?: string | null } | null }) {
  const { t } = useI18n();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ medication: "", start_date: todayISO(), end_date: "", basis: "" });
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  useEffect(() => {
    if (open && vetRecord) setF((x) => ({ ...x, medication: vetRecord.medication || "", start_date: vetRecord.date || todayISO() }));
  }, [open, vetRecord]);
  const submit = () => {
    const e: Record<string, string> = {};
    if (!animal && !a) e.animal = t("Выберите животное");
    if (f.medication.trim().length < 2) e.medication = t("Укажите препарат");
    if (f.basis.trim().length < 5) e.basis = t("Укажите основание: инструкцию и срок выведения");
    if (f.end_date && f.end_date < f.start_date) e.end_date = t("Раньше даты начала");
    setErr(e);
    if (Object.keys(e).length) return;
    run("/api/milk-safety", { ...f, end_date: f.end_date || null, animal_id: animal?.id ?? a!.id, vet_record_id: vetRecord?.id ?? null }, t("Ограничение установлено"));
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("Ограничение на молоко")}
      width={580}
      description={t("Срок не рассчитывается автоматически. Укажите дату окончания только если она подтверждена инструкцией к препарату и фактическим введением.")}
      footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} label={t("Установить ограничение")} />}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} />
        </div>
        <Field label={t("Препарат *")} error={err.medication} className="sm:col-span-2">
          <input className="input" value={f.medication} onChange={(e) => setF({ ...f, medication: e.target.value })} />
        </Field>
        <Field label={t("Начало *")}>
          <input type="date" className="input" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
        </Field>
        <Field label={t("Окончание (если подтверждено)")} error={err.end_date} hint={t("Пусто — бессрочно до снятия ветврачом")}>
          <input type="date" className="input" min={f.start_date} value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} />
        </Field>
        <Field label={t("Основание *")} error={err.basis} className="sm:col-span-2" hint={t("Например: инструкция по применению, раздел «Особые указания», срок выведения из молока — N суток")}>
          <textarea className="input" rows={3} value={f.basis} onChange={(e) => setF({ ...f, basis: e.target.value })} aria-invalid={!!err.basis} />
        </Field>
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}

// --------------------------------------------------------------------------- departure
export function DepartureDialog({ open, onClose, onSaved, animal }: Base) {
  const { t } = useI18n();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), type: "culled", reason: "", destination: "", weight_kg: "" });
  const [confirm, setConfirm] = useState(false);
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const target = animal ?? a;
  const submit = () => {
    const e: Record<string, string> = {};
    if (!target) e.animal = t("Выберите животное");
    if (f.reason.trim().length < 2) e.reason = t("Укажите причину");
    setErr(e);
    if (Object.keys(e).length) return;
    if (!confirm) return setConfirm(true);
    run("/api/departures", { ...f, animal_id: target!.id, destination: f.destination || null, weight_kg: f.weight_kg ? Number(f.weight_kg) : null }, t("Выбытие зарегистрировано, статус обновлён"));
  };
  const label = { sold: t("Продажа"), culled: t("Выбраковка"), dead: t("Падёж") }[f.type];
  return (
    <Dialog
      open={open}
      onClose={() => {
        setConfirm(false);
        onClose();
      }}
      title={t("Выбытие животного")}
      width={560}
      footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} label={confirm ? t("Подтвердить выбытие") : t("Продолжить")} />}
    >
      {confirm ? (
        <div className="rounded-xl border border-warn/30 bg-warn-soft p-4 text-[13.5px]">
          <div className="font-semibold text-warn">{t("Проверьте перед подтверждением")}</div>
          <p className="mt-1 text-ink-2">
            {t("Животное № {inventory_number} ({name}) получит статус «{label}» с {date}. После выбытия регистрация новых событий станет недоступна. Действие будет записано в журнал аудита.", { inventory_number: target?.inventory_number, name: target?.name || t("без клички"), label, date: fmtDate(f.date) })}
          </p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <AnimalField animal={animal} value={a} onChange={setA} error={err.animal} />
          </div>
          <Field label={t("Вид выбытия *")}>
            <Seg value={f.type} onChange={(v) => setF({ ...f, type: v })} options={[{ value: "sold", label: t("Продажа") }, { value: "culled", label: t("Выбраковка") }, { value: "dead", label: t("Падёж") }]} />
          </Field>
          <Field label={t("Дата *")}>
            <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
          </Field>
          <Field label={t("Причина *")} error={err.reason} className="sm:col-span-2">
            <input className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          </Field>
          <Field label={t("Покупатель / место")}>
            <input className="input" value={f.destination} onChange={(e) => setF({ ...f, destination: e.target.value })} />
          </Field>
          <Field label={t("Живая масса, кг")}>
            <input className="input" inputMode="decimal" value={f.weight_kg} onChange={(e) => setF({ ...f, weight_kg: e.target.value })} />
          </Field>
        </div>
      )}
      <ServerError text={serverError} />
    </Dialog>
  );
}

// --------------------------------------------------------------------------- vet events
export function VetEventDialog({ open, onClose, onSaved }: Base) {
  const { t } = useI18n();
  const dicts = useDicts();
  const [a, setA] = useState<RegistryRow | null>(null);
  const [f, setF] = useState({ date: todayISO(), event_type: "vaccination", title: "", product: "", scope: "group", group_id: "", notes: "" });
  const [err, setErr] = useState<Record<string, string>>({});
  const { busy, serverError, run } = useSubmit(onClose, onSaved);
  const submit = () => {
    const e: Record<string, string> = {};
    if (f.title.trim().length < 2) e.title = t("Укажите мероприятие");
    if (f.scope === "group" && !f.group_id) e.group = t("Выберите группу");
    if (f.scope === "animal" && !a) e.animal = t("Выберите животное");
    setErr(e);
    if (Object.keys(e).length) return;
    run("/api/veterinary-events", { ...f, group_id: f.group_id ? Number(f.group_id) : null, animal_id: a?.id ?? null, product: f.product || null }, t("Мероприятие зарегистрировано"));
  };
  return (
    <Dialog open={open} onClose={onClose} title={t("Ветеринарное мероприятие")} width={600} footer={<Footer onClose={onClose} onSubmit={submit} busy={busy} />}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("Вид")}>
          <select className="input" value={f.event_type} onChange={(e) => setF({ ...f, event_type: e.target.value })}>
            <option value="vaccination">{t("Вакцинация")}</option>
            <option value="test">{t("Исследование")}</option>
            <option value="exam">{t("Плановый осмотр")}</option>
            <option value="treatment">{t("Обработка")}</option>
            <option value="other">{t("Другое")}</option>
          </select>
        </Field>
        <Field label={t("Дата")}>
          <input type="date" className="input" max={todayISO()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label={t("Мероприятие *")} error={err.title} className="sm:col-span-2">
          <input className="input" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder={t("Например: вакцинация против ящура")} />
        </Field>
        <Field label={t("Препарат / вакцина")}>
          <input className="input" value={f.product} onChange={(e) => setF({ ...f, product: e.target.value })} />
        </Field>
        <Field label={t("Охват")}>
          <Seg value={f.scope} onChange={(v) => setF({ ...f, scope: v })} options={[{ value: "group", label: t("Группа") }, { value: "animal", label: t("Животное") }, { value: "herd", label: t("Всё стадо") }]} />
        </Field>
        {f.scope === "group" && (
          <Field label={t("Группа *")} error={err.group} className="sm:col-span-2" hint={t("Количество голов будет взято из текущего состава группы")}>
            <select className="input" value={f.group_id} onChange={(e) => setF({ ...f, group_id: e.target.value })}>
              <option value="">{t("Выберите")}</option>
              {dicts?.groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {tData(g.name)}
                </option>
              ))}
            </select>
          </Field>
        )}
        {f.scope === "animal" && (
          <div className="sm:col-span-2">
            <AnimalField value={a} onChange={setA} error={err.animal} />
          </div>
        )}
        <Field label={t("Примечание")} className="sm:col-span-2">
          <input className="input" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
        </Field>
      </div>
      <ServerError text={serverError} />
    </Dialog>
  );
}
