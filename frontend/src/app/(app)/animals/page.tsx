"use client";

import type { RowSelectionState } from "@tanstack/react-table";
import { ArrowLeftRight, Download, Plus, QrCode, Rows3, Rows4, Search, ShieldAlert, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { InzhBadge, Pill, SeverityDot, StatusPill } from "@/components/ui/Badges";
import { type Col, DataTable, selectColumn } from "@/components/ui/DataTable";
import { Dialog, Field } from "@/components/ui/Dialog";
import { PageHeader, Pagination, Seg } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, plural, SEVERITY_LABEL, todayISO } from "@/lib/format";
import type { Dictionaries, Page, RegistryRow } from "@/lib/types";
import { useI18n, tData } from "@/i18n";

function RegistryInner() {
  const { t } = useI18n();
  const router = useRouter();
  const sp = useSearchParams();
  const { can } = useAuth();
  const toast = useToast();
  const dicts = useApi<Dictionaries>("/api/dictionaries");
  const [q, setQ] = useState(sp.get("q") || "");
  const [debounced, setDebounced] = useState(q);
  const f = {
    status: sp.get("status") ?? "active",
    group_id: sp.get("group_id") || "",
    breed_id: sp.get("breed_id") || "",
    sex: sp.get("sex") || "",
    alerts: sp.get("alerts") || "",
    restricted: sp.get("restricted") || "",
    sort: sp.get("sort") || "inventory_number",
    order: (sp.get("order") as "asc" | "desc") || "asc",
    page: Number(sp.get("page") || 1),
  };
  const [dense, setDense] = useState(false);
  const [selection, setSelection] = useState<RowSelectionState>({});
  const [createOpen, setCreateOpen] = useState(sp.get("new") === "1");
  const [moveOpen, setMoveOpen] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  const setParams = (patch: Record<string, string | number | null>, resetPage = true) => {
    const p = new URLSearchParams(sp.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === "") p.delete(k);
      else p.set(k, String(v));
    }
    if (resetPage && !("page" in patch)) p.delete("page");
    p.delete("new");
    router.replace(`/animals?${p.toString()}`, { scroll: false });
  };
  useEffect(() => {
    if (debounced !== (sp.get("q") || "")) setParams({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced]);

  const pageSize = dense ? 50 : 25;
  const query = new URLSearchParams({
    ...(debounced && { q: debounced }),
    ...(f.status !== "all" && { status: f.status === "departed" ? "sold,culled,dead,departed" : f.status }),
    ...(f.group_id && { group_id: f.group_id }),
    ...(f.breed_id && { breed_id: f.breed_id }),
    ...(f.sex && { sex: f.sex }),
    ...(f.alerts && { alerts: "true" }),
    ...(f.restricted && { restricted: "true" }),
    sort: f.sort,
    order: f.order,
    page: String(f.page),
    page_size: String(pageSize),
  });
  const { data, loading, error, reload } = useApi<Page<RegistryRow>>(`/api/animals?${query}`, { keepPrevious: true });
  const selectedIds = Object.keys(selection).filter((k) => selection[k]);

  const columns = useMemo<Col<RegistryRow>[]>(
    () => [
      selectColumn<RegistryRow>(),
      {
        id: "inv",
        header: t("Инв. №"),
        meta: { sortKey: "inventory_number", width: 90 },
        cell: ({ row: { original: a } }) => <span className="tnum font-semibold">{a.inventory_number || "—"}</span>,
      },
      {
        id: "name",
        header: t("Животное"),
        meta: { sortKey: "name" },
        cell: ({ row: { original: a } }) => (
          <div className="min-w-0">
            <div className="truncate font-medium">{a.name || <span className="text-ink-3">{t("без клички")}</span>}</div>
            <div className="truncate text-[12px] text-ink-3">{a.sex === "M" ? t("Самец") : t("Самка")} · {a.age || t("возраст неизвестен")}</div>
          </div>
        ),
      },
      {
        id: "inzh",
        header: t("ИНЖ"),
        meta: { sortKey: "inzh" },
        cell: ({ row: { original: a } }) => (
          <div className="flex items-center gap-2">
            <span className="tnum font-mono text-[12.5px]">{a.inzh || a.inzh_raw || "—"}</span>
            <InzhBadge status={a.inzh_status} />
          </div>
        ),
      },
      { id: "breed", header: t("Порода"), meta: { sortKey: "breed" }, cell: ({ row: { original: a } }) => <span className="text-ink-2">{a.breed || "—"}</span> },
      { id: "birth", header: t("Рождение"), meta: { sortKey: "birth_date", width: 104 }, cell: ({ row: { original: a } }) => <span className="tnum text-ink-2">{fmtDate(a.birth_date)}</span> },
      { id: "group", header: t("Группа"), meta: { sortKey: "group" }, cell: ({ row: { original: a } }) => a.group || <span className="text-ink-3">—</span> },
      { id: "status", header: t("Статус"), meta: { sortKey: "status", width: 130 }, cell: ({ row: { original: a } }) => <StatusPill status={a.status} label={tData(a.status_label)} /> },
      {
        id: "alerts",
        header: t("Сигналы"),
        meta: { sortKey: "alerts", width: 150 },
        cell: ({ row: { original: a } }) => (
          <div className="flex items-center gap-1.5">
            {a.restricted && (
              <Pill tone="warn" title={t("Действующее ограничение на молоко")}>
                <ShieldAlert size={12} />{" "}{t("Молоко")}
              </Pill>
            )}
            {a.alerts > 0 && (
              <span className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-2" title={t("Открытых замечаний: {alerts}; наивысшая важность: {v}", { alerts: a.alerts, v: SEVERITY_LABEL[a.alert_severity || "low"] })}>
                <SeverityDot severity={a.alert_severity} />
                <span className="tnum">{a.alerts}</span>
              </span>
            )}
            {!a.restricted && !a.alerts && <span className="text-ink-3">—</span>}
          </div>
        ),
      },
      {
        id: "qr",
        header: "",
        meta: { width: 44 },
        cell: ({ row: { original: a } }) => (
          <button
            className="btn btn-ghost btn-sm btn-icon"
            title={t("QR и документы")}
            onClick={(e) => {
              e.stopPropagation();
              router.push(`/animals/${a.id}?tab=documents`);
            }}
          >
            <QrCode size={15} />
          </button>
        ),
      },
    ],
    [router, t],
  );

  const exportFile = async (ids?: string[]) => {
    try {
      const params: Record<string, string> = { fmt: "xlsx" };
      query.forEach((v, k) => !["page", "page_size", "sort", "order"].includes(k) && (params[k] = v));
      if (ids?.length) params.ids = ids.join(",");
      await download("/api/animals/export", "registry.xlsx", params);
    } catch (e) {
      toast({ kind: "error", title: t("Экспорт не выполнен"), text: (e as Error).message });
    }
  };

  return (
    <div className="anim-fade-up">
      <PageHeader
        title={t("Реестр животных")}
        description={t("Поиск по инвентарному номеру (включая исторические), ИНЖ, кличке и иностранному номеру. Инвентарные номера могут повторяться у разных животных в разные периоды.")}
        actions={
          <>
            {can("export:run") && (
              <button className="btn btn-secondary" onClick={() => exportFile()}>
                <Download size={15} />{" "}{t("Экспорт")}
              </button>
            )}
            {can("animals:write") && (
              <button className="btn btn-primary" onClick={() => setCreateOpen(true)}>
                <Plus size={15} />{" "}{t("Животное")}
              </button>
            )}
          </>
        }
      />
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative min-w-[240px] flex-1">
            <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
            <input className="input pl-9" placeholder={t("Инв. №, ИНЖ, кличка…")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={t("Поиск")} />
            {q && (
              <button className="absolute top-1/2 right-2.5 -translate-y-1/2 text-ink-3 hover:text-ink" onClick={() => setQ("")} aria-label={t("Очистить")}>
                <X size={14} />
              </button>
            )}
          </div>
          <Seg
            value={f.status as "active"}
            onChange={(v) => setParams({ status: v })}
            options={[
              { value: "active", label: t("В стаде") },
              { value: "departed" as "active", label: t("Выбывшие") },
              { value: "all" as "active", label: t("Все") },
            ]}
          />
          <select className="input w-auto" value={f.group_id} onChange={(e) => setParams({ group_id: e.target.value })} aria-label={t("Группа")}>
            <option value="">{t("Все группы")}</option>
            {dicts.data?.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {tData(g.name)}
              </option>
            ))}
          </select>
          <select className="input w-auto" value={f.breed_id} onChange={(e) => setParams({ breed_id: e.target.value })} aria-label={t("Порода")}>
            <option value="">{t("Все породы")}</option>
            {dicts.data?.breeds.map((b) => (
              <option key={b.id} value={b.id}>
                {tData(b.name)}
              </option>
            ))}
          </select>
          <select className="input w-auto" value={f.sex} onChange={(e) => setParams({ sex: e.target.value })} aria-label={t("Пол")}>
            <option value="">{t("Пол: все")}</option>
            <option value="F">{t("Самки")}</option>
            <option value="M">{t("Самцы")}</option>
          </select>
          <button className={`btn btn-sm ${f.alerts ? "btn-primary" : "btn-secondary"}`} onClick={() => setParams({ alerts: f.alerts ? null : "1" })}>
            {t("С замечаниями")}
          </button>
          <button className={`btn btn-sm ${f.restricted ? "btn-primary" : "btn-secondary"}`} onClick={() => setParams({ restricted: f.restricted ? null : "1" })}>
            {t("Ограничение на молоко")}
          </button>
          <button className="btn btn-ghost btn-sm btn-icon ml-auto" onClick={() => setDense((d) => !d)} title={dense ? t("Обычная плотность") : t("Компактная таблица")}>
            {dense ? <Rows3 size={16} /> : <Rows4 size={16} />}
          </button>
        </div>
        {selectedIds.length > 0 && (
          <div className="anim-fade flex items-center gap-2 border-b border-line bg-accent-soft/60 px-4 py-2 text-[13px]">
            <span className="font-medium">
              {t("Выбрано {length}", { length: selectedIds.length })}{" "}{plural(selectedIds.length, t("животное"), t("животных"), t("животных"))}
            </span>
            {can("movements:write") && (
              <button className="btn btn-secondary btn-sm" onClick={() => setMoveOpen(true)}>
                <ArrowLeftRight size={14} />{" "}{t("Перевести в группу")}
              </button>
            )}
            {can("export:run") && (
              <button className="btn btn-secondary btn-sm" onClick={() => exportFile(selectedIds)}>
                <Download size={14} />{" "}{t("Экспорт выбранных")}
              </button>
            )}
            <button className="btn btn-ghost btn-sm" onClick={() => setSelection({})}>
              {t("Снять выделение")}
            </button>
          </div>
        )}
        <DataTable
          columns={columns}
          data={data?.items}
          loading={loading}
          error={error}
          retry={reload}
          dense={dense}
          getRowId={(r) => String(r.id)}
          selection={selection}
          onSelectionChange={setSelection}
          onRowClick={(r) => router.push(`/animals/${r.id}`)}
          sort={{ key: f.sort, order: f.order }}
          onSort={(k) => setParams({ sort: k, order: f.sort === k && f.order === "asc" ? "desc" : "asc" })}
          minWidth={980}
          footer={data && <Pagination page={f.page} pageSize={pageSize} total={data.total} onPage={(p) => setParams({ page: p }, false)} />}
        />
      </div>
      <CreateAnimalDialog open={createOpen} onClose={() => setCreateOpen(false)} dicts={dicts.data} onCreated={(id) => router.push(`/animals/${id}`)} />
      <BulkMoveDialog
        open={moveOpen}
        onClose={() => setMoveOpen(false)}
        ids={selectedIds}
        dicts={dicts.data}
        onDone={() => {
          setSelection({});
          invalidate("/api/animals");
          reload();
        }}
      />
    </div>
  );
}

function CreateAnimalDialog({ open, onClose, dicts, onCreated }: { open: boolean; onClose: () => void; dicts?: Dictionaries; onCreated: (id: number) => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [form, setForm] = useState({ inventory_number: "", inzh: "", name: "", sex: "F", breed_id: "", birth_date: "", group_id: "", origin_type: "own", origin_country: "", arrival_date: "", father_bull_id: "", notes: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const submit = async () => {
    const e: Record<string, string> = {};
    if (!form.inventory_number.trim()) e.inventory_number = t("Укажите инвентарный номер");
    if (!form.birth_date) e.birth_date = t("Укажите дату рождения");
    if (form.inzh && !/^\s*k\s*z\s*t[\s\d]{9,}$/i.test(form.inzh)) e.inzh = t("Формат: KZT и 9 цифр");
    if (form.origin_type !== "own" && !form.arrival_date) e.arrival_date = t("Для покупки/импорта укажите дату поступления");
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : ["breed_id", "group_id", "father_bull_id"].includes(k) ? Number(v) : v]));
      const a = await api<{ id: number }>("/api/animals", { body });
      toast({ kind: "success", title: t("Животное зарегистрировано"), text: t("Инв. № {inventory_number}", { inventory_number: form.inventory_number }) });
      invalidate("/api/animals");
      onClose();
      onCreated(a.id);
    } catch (err) {
      toast({ kind: "error", title: t("Не удалось сохранить"), text: (err as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("Регистрация животного")}
      description={t("ИНЖ проверяется на формат и уникальность. Инвентарный номер не может совпадать с номером животного в стаде.")}
      width={640}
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
        <Field label={t("Инвентарный № *")} error={errors.inventory_number}>
          <input className="input" value={form.inventory_number} onChange={(e) => set("inventory_number", e.target.value)} aria-invalid={!!errors.inventory_number} />
        </Field>
        <Field label={t("ИНЖ")} error={errors.inzh} hint={t("KZT + 9 цифр; пробелы допускаются")}>
          <input className="input font-mono" value={form.inzh} onChange={(e) => set("inzh", e.target.value)} aria-invalid={!!errors.inzh} placeholder="KZT123456789" />
        </Field>
        <Field label={t("Кличка")}>
          <input className="input" value={form.name} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <Field label={t("Пол *")}>
          <Seg value={form.sex} onChange={(v) => set("sex", v)} options={[{ value: "F", label: t("Самка") }, { value: "M", label: t("Самец") }]} />
        </Field>
        <Field label={t("Дата рождения *")} error={errors.birth_date}>
          <input type="date" className="input" max={todayISO()} value={form.birth_date} onChange={(e) => set("birth_date", e.target.value)} aria-invalid={!!errors.birth_date} />
        </Field>
        <Field label={t("Порода")}>
          <select className="input" value={form.breed_id} onChange={(e) => set("breed_id", e.target.value)}>
            <option value="">{t("Не указана")}</option>
            {dicts?.breeds.map((b) => (
              <option key={b.id} value={b.id}>
                {tData(b.name)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Технологическая группа")}>
          <select className="input" value={form.group_id} onChange={(e) => set("group_id", e.target.value)}>
            <option value="">{t("Не указана")}</option>
            {dicts?.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {tData(g.name)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Отец (бык)")}>
          <select className="input" value={form.father_bull_id} onChange={(e) => set("father_bull_id", e.target.value)}>
            <option value="">{t("Не указан")}</option>
            {dicts?.bulls.map((b) => (
              <option key={b.id} value={b.id}>
                {tData(b.name)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Происхождение")}>
          <select className="input" value={form.origin_type} onChange={(e) => set("origin_type", e.target.value)}>
            <option value="own">{t("Собственное воспроизводство")}</option>
            <option value="purchase">{t("Покупка")}</option>
            <option value="import">{t("Импорт")}</option>
          </select>
        </Field>
        <Field label={t("Дата поступления")} error={errors.arrival_date}>
          <input type="date" className="input" max={todayISO()} value={form.arrival_date} onChange={(e) => set("arrival_date", e.target.value)} disabled={form.origin_type === "own"} />
        </Field>
        <Field label={t("Примечание")} className="sm:col-span-2">
          <textarea className="input" rows={2} value={form.notes} onChange={(e) => set("notes", e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}

function BulkMoveDialog({ open, onClose, ids, dicts, onDone }: { open: boolean; onClose: () => void; ids: string[]; dicts?: Dictionaries; onDone: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [group, setGroup] = useState("");
  const [date, setDate] = useState(todayISO());
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!group) return;
    setBusy(true);
    let ok = 0;
    const failed: string[] = [];
    for (const id of ids) {
      try {
        await api("/api/movements", { body: { animal_id: Number(id), date, to_group_id: Number(group), reason: reason || null } });
        ok++;
      } catch (e) {
        failed.push((e as ApiError).message);
      }
    }
    setBusy(false);
    toast({
      kind: failed.length ? "info" : "success",
      title: t("Переведено: {ok} из {length}", { ok, length: ids.length }),
      text: failed.length ? t("Не выполнено {length}: {v}", { length: failed.length, v: [...new Set(failed)].slice(0, 2).join("; ") }) : undefined,
    });
    onClose();
    onDone();
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("Групповой перевод")}
      description={t("Будет создано {length} записей о перемещении. Животные, уже находящиеся в выбранной группе или выбывшие, будут пропущены.", { length: ids.length })}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>
            {t("Отмена")}
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={!group || busy}>
            {t("Перевести")}
          </button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("В группу *")}>
          <select className="input" value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">{t("Выберите группу")}</option>
            {dicts?.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {tData(g.name)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Дата перевода")}>
          <input type="date" className="input" max={todayISO()} value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label={t("Причина")} className="sm:col-span-2">
          <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("Например: плановый перевод")} />
        </Field>
      </div>
    </Dialog>
  );
}

export default function RegistryPage() {
  return (
    <Suspense>
      <RegistryInner />
    </Suspense>
  );
}
