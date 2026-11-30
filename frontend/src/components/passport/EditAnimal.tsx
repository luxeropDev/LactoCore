"use client";

import { useEffect, useState } from "react";
import { Dialog, Field } from "@/components/ui/Dialog";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import type { Dictionaries } from "@/lib/types";
import type { Passport } from "./types";
import { tData, useI18n } from "@/i18n";

export function EditAnimalDialog({ open, onClose, onSaved, p }: { open: boolean; onClose: () => void; onSaved: () => void; p: Passport }) {
  const { t } = useI18n();
  const dicts = useApi<Dictionaries>("/api/dictionaries").data;
  const toast = useToast();
  const init = () => ({
    name: p.name || "",
    inzh: p.inzh || p.inzh_raw || "",
    inventory_number: p.inventory_number || "",
    breed_id: "",
    birth_date: p.birth_date || "",
    notes: p.notes || "",
    needs_review: p.needs_review,
    reason: "",
  });
  const [f, setF] = useState(init);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (open) {
      setF(init());
      setErr(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const submit = async () => {
    if (f.reason.trim().length < 3) return setErr(t("Укажите основание изменения — оно сохраняется в журнале аудита"));
    const body: Record<string, unknown> = { reason: f.reason };
    if (f.name !== (p.name || "")) body.name = f.name || null;
    if (f.inzh && f.inzh !== (p.inzh || p.inzh_raw || "")) body.inzh = f.inzh;
    if (f.inventory_number !== (p.inventory_number || "")) body.inventory_number = f.inventory_number;
    if (f.breed_id) body.breed_id = Number(f.breed_id);
    if (f.birth_date && f.birth_date !== p.birth_date) body.birth_date = f.birth_date;
    if (f.notes !== (p.notes || "")) body.notes = f.notes || null;
    if (f.needs_review !== p.needs_review) body.needs_review = f.needs_review;
    setBusy(true);
    setErr(null);
    try {
      await api(`/api/animals/${p.id}`, { method: "PATCH", body });
      toast({ kind: "success", title: t("Данные обновлены"), text: t("Предыдущие идентификаторы сохранены в истории") });
      invalidate("/api/animals");
      onClose();
      onSaved();
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("Изменение данных реестра")}
      width={600}
      description={t("Смена ИНЖ или инвентарного номера не перезаписывает историю: прежнее значение закрывается датой и остаётся в паспорте.")}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>
            {t("Отмена")}
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={busy}>
            {t("Сохранить")}
          </button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("Кличка")}>
          <input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        </Field>
        <Field label={t("ИНЖ")} hint={p.inzh_status !== "valid" ? t("Текущий статус: {inzh_status}", { inzh_status: p.inzh_status }) : undefined}>
          <input className="input font-mono" value={f.inzh} onChange={(e) => setF({ ...f, inzh: e.target.value })} />
        </Field>
        <Field label={t("Инвентарный №")}>
          <input className="input" value={f.inventory_number} onChange={(e) => setF({ ...f, inventory_number: e.target.value })} />
        </Field>
        <Field label={t("Дата рождения")}>
          <input type="date" className="input" value={f.birth_date} onChange={(e) => setF({ ...f, birth_date: e.target.value })} />
        </Field>
        <Field label={t("Порода")} hint={t("Сейчас: {breed}", { breed: tData(p.breed) || t("не указана") })}>
          <select className="input" value={f.breed_id} onChange={(e) => setF({ ...f, breed_id: e.target.value })}>
            <option value="">{t("Без изменений")}</option>
            {dicts?.breeds.map((b) => (
              <option key={b.id} value={b.id}>
                {tData(b.name)}
              </option>
            ))}
          </select>
        </Field>
        <label className="flex items-center gap-2 self-end pb-2 text-[13px]">
          <input type="checkbox" className="accent-[var(--accent)]" checked={f.needs_review} onChange={(e) => setF({ ...f, needs_review: e.target.checked })} />{" "}{t("Требует проверки")}
        </label>
        <Field label={t("Примечание")} className="sm:col-span-2">
          <textarea className="input" rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
        </Field>
        <Field label={t("Основание изменения *")} className="sm:col-span-2">
          <input className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder={t("Например: сверено с биркой и паспортом")} />
        </Field>
      </div>
      {err && <div className="mt-4 rounded-xl bg-crit-soft px-3 py-2.5 text-[13px] text-crit">{err}</div>}
    </Dialog>
  );
}
