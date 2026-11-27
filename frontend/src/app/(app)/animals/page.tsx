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

function RegistryInner() {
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
        header: "Инв. №",
        meta: { sortKey: "inventory_number", width: 90 },
        cell: ({ row: { original: a } }) => <span className="tnum font-semibold">{a.inventory_number || "—"}</span>,
      },
      {
        id: "name",
        header: "Животное",
        meta: { sortKey: "name" },
        cell: ({ row: { original: a } }) => (
          <div className="min-w-0">
            <div className="truncate font-medium">{a.name || <span className="text-ink-3">без клички</span>}</div>
            <div className="truncate text-[12px] text-ink-3">{a.sex === "M" ? "Самец" : "Самка"} · {a.age || "возраст неизвестен"}</div>
          </div>
        ),
      },
      {
        id: "inzh",
        header: "ИНЖ",
        meta: { sortKey: "inzh" },
        cell: ({ row: { original: a } }) => (
          <div className="flex items-center gap-2">
            <span className="tnum font-mono text-[12.5px]">{a.inzh || a.inzh_raw || "—"}</span>
            <InzhBadge status={a.inzh_status} />
          </div>
        ),
      },
      { id: "breed", header: "Порода", meta: { sortKey: "breed" }, cell: ({ row: { original: a } }) => <span className="text-ink-2">{a.breed || "—"}</span> },
      { id: "birth", header: "Рождение", meta: { sortKey: "birth_date", width: 104 }, cell: ({ row: { original: a } }) => <span className="tnum text-ink-2">{fmtDate(a.birth_date)}</span> },
      { id: "group", header: "Группа", meta: { sortKey: "group" }, cell: ({ row: { original: a } }) => a.group || <span className="text-ink-3">—</span> },
      { id: "status", header: "Статус", meta: { sortKey: "status", width: 130 }, cell: ({ row: { original: a } }) => <StatusPill status={a.status} label={a.status_label} /> },
      {
        id: "alerts",
        header: "Сигналы",
        meta: { sortKey: "alerts", width: 150 },
        cell: ({ row: { original: a } }) => (
          <div className="flex items-center gap-1.5">
            {a.restricted && (
              <Pill tone="warn" title="Действующее ограничение на молоко">
                <ShieldAlert size={12} /> Молоко
              </Pill>
            )}
            {a.alerts > 0 && (
              <span className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-2" title={`Открытых замечаний: ${a.alerts}; наивысшая важность: ${SEVERITY_LABEL[a.alert_severity || "low"]}`}>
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
            title="QR и документы"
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
    [router],
  );

  const exportFile = async (ids?: string[]) => {
    try {
      const params: Record<string, string> = { fmt: "xlsx" };
      query.forEach((v, k) => !["page", "page_size", "sort", "order"].includes(k) && (params[k] = v));
      if (ids?.length) params.ids = ids.join(",");
      await download("/api/animals/export", "registry.xlsx", params);
    } catch (e) {
      toast({ kind: "error", title: "Экспорт не выполнен", text: (e as Error).message });
    }
  };

  return (
    <div className="anim-fade-up">
      <PageHeader
        title="Реестр животных"
        description="Поиск по инвентарному номеру (включая исторические), ИНЖ, кличке и иностранному номеру. Инвентарные номера могут повторяться у разных животных в разные периоды."
        actions={
          <>
            {can("export:run") && (
              <button className="btn btn-secondary" onClick={() => exportFile()}>
                <Download size={15} /> Экспорт
              </button>
            )}
            {can("animals:write") && (
              <button className="btn btn-primary" onClick={() => setCreateOpen(true)}>
                <Plus size={15} /> Животное
              </button>
            )}
          </>
        }
      />
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative min-w-[240px] flex-1">
            <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
            <input className="input pl-9" placeholder="Инв. №, ИНЖ, кличка…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Поиск" />
            {q && (
              <button className="absolute top-1/2 right-2.5 -translate-y-1/2 text-ink-3 hover:text-ink" onClick={() => setQ("")} aria-label="Очистить">
                <X size={14} />
              </button>
            )}
          </div>
          <Seg
            value={f.status as "active"}
            onChange={(v) => setParams({ status: v })}
            options={[
              { value: "active", label: "В стаде" },
              { value: "departed" as "active", label: "Выбывшие" },
              { value: "all" as "active", label: "Все" },
            ]}
          />
          <select className="input w-auto" value={f.group_id} onChange={(e) => setParams({ group_id: e.target.value })} aria-label="Группа">
            <option value="">Все группы</option>
            {dicts.data?.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
          <select className="input w-auto" value={f.breed_id} onChange={(e) => setParams({ breed_id: e.target.value })} aria-label="Порода">
            <option value="">Все породы</option>
            {dicts.data?.breeds.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          <select className="input w-auto" value={f.sex} onChange={(e) => setParams({ sex: e.target.value })} aria-label="Пол">
            <option value="">Пол: все</option>
            <option value="F">Самки</option>
            <option value="M">Самцы</option>
          </select>
          <button className={`btn btn-sm ${f.alerts ? "btn-primary" : "btn-secondary"}`} onClick={() => setParams({ alerts: f.alerts ? null : "1" })}>
            С замечаниями
          </button>
          <button className={`btn btn-sm ${f.restricted ? "btn-primary" : "btn-secondary"}`} onClick={() => setParams({ restricted: f.restricted ? null : "1" })}>
            Ограничение на молоко
          </button>
          <button className="btn btn-ghost btn-sm btn-icon ml-auto" onClick={() => setDense((d) => !d)} title={dense ? "Обычная плотность" : "Компактная таблица"}>
            {dense ? <Rows3 size={16} /> : <Rows4 size={16} />}
          </button>
        </div>
        {selectedIds.length > 0 && (
          <div className="anim-fade flex items-center gap-2 border-b border-line bg-accent-soft/60 px-4 py-2 text-[13px]">
            <span className="font-medium">
              Выбрано {selectedIds.length} {plural(selectedIds.length, "животное", "животных", "животных")}
            </span>
            {can("movements:write") && (
              <button className="btn btn-secondary btn-sm" onClick={() => setMoveOpen(true)}>
                <ArrowLeftRight size={14} /> Перевести в группу
              </button>
            )}
            {can("export:run") && (
              <button className="btn btn-secondary btn-sm" onClick={() => exportFile(selectedIds)}>
                <Download size={14} /> Экспорт выбранных
              </button>
            )}
            <button className="btn btn-ghost btn-sm" onClick={() => setSelection({})}>
              Снять выделение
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
  const toast = useToast();
  const [form, setForm] = useState({ inventory_number: "", inzh: "", name: "", sex: "F", breed_id: "", birth_date: "", group_id: "", origin_type: "own", origin_country: "", arrival_date: "", father_bull_id: "", notes: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const submit = async () => {
    const e: Record<string, string> = {};
    if (!form.inventory_number.trim()) e.inventory_number = "Укажите инвентарный номер";
    if (!form.birth_date) e.birth_date = "Укажите дату рождения";
    if (form.inzh && !/^\s*k\s*z\s*t[\s\d]{9,}$/i.test(form.inzh)) e.inzh = "Формат: KZT и 9 цифр";
    if (form.origin_type !== "own" && !form.arrival_date) e.arrival_date = "Для покупки/импорта укажите дату поступления";
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : ["breed_id", "group_id", "father_bull_id"].includes(k) ? Number(v) : v]));
      const a = await api<{ id: number }>("/api/animals", { body });
      toast({ kind: "success", title: "Животное зарегистрировано", text: `Инв. № ${form.inventory_number}` });
      invalidate("/api/animals");
      onClose();
      onCreated(a.id);
    } catch (err) {
      toast({ kind: "error", title: "Не удалось сохранить", text: (err as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Регистрация животного"
      description="ИНЖ проверяется на формат и уникальность. Инвентарный номер не может совпадать с номером животного в стаде."
      width={640}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={busy}>
            Сохранить
          </button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Инвентарный № *" error={errors.inventory_number}>
          <input className="input" value={form.inventory_number} onChange={(e) => set("inventory_number", e.target.value)} aria-invalid={!!errors.inventory_number} />
        </Field>
        <Field label="ИНЖ" error={errors.inzh} hint="KZT + 9 цифр; пробелы допускаются">
          <input className="input font-mono" value={form.inzh} onChange={(e) => set("inzh", e.target.value)} aria-invalid={!!errors.inzh} placeholder="KZT123456789" />
        </Field>
        <Field label="Кличка">
          <input className="input" value={form.name} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <Field label="Пол *">
          <Seg value={form.sex} onChange={(v) => set("sex", v)} options={[{ value: "F", label: "Самка" }, { value: "M", label: "Самец" }]} />
        </Field>
        <Field label="Дата рождения *" error={errors.birth_date}>
          <input type="date" className="input" max={todayISO()} value={form.birth_date} onChange={(e) => set("birth_date", e.target.value)} aria-invalid={!!errors.birth_date} />
        </Field>
        <Field label="Порода">
          <select className="input" value={form.breed_id} onChange={(e) => set("breed_id", e.target.value)}>
            <option value="">Не указана</option>
            {dicts?.breeds.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Технологическая группа">
          <select className="input" value={form.group_id} onChange={(e) => set("group_id", e.target.value)}>
            <option value="">Не указана</option>
            {dicts?.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Отец (бык)">
          <select className="input" value={form.father_bull_id} onChange={(e) => set("father_bull_id", e.target.value)}>
            <option value="">Не указан</option>
            {dicts?.bulls.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Происхождение">
          <select className="input" value={form.origin_type} onChange={(e) => set("origin_type", e.target.value)}>
            <option value="own">Собственное воспроизводство</option>
            <option value="purchase">Покупка</option>
            <option value="import">Импорт</option>
          </select>
        </Field>
        <Field label="Дата поступления" error={errors.arrival_date}>
          <input type="date" className="input" max={todayISO()} value={form.arrival_date} onChange={(e) => set("arrival_date", e.target.value)} disabled={form.origin_type === "own"} />
        </Field>
        <Field label="Примечание" className="sm:col-span-2">
          <textarea className="input" rows={2} value={form.notes} onChange={(e) => set("notes", e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}

function BulkMoveDialog({ open, onClose, ids, dicts, onDone }: { open: boolean; onClose: () => void; ids: string[]; dicts?: Dictionaries; onDone: () => void }) {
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
      title: `Переведено: ${ok} из ${ids.length}`,
      text: failed.length ? `Не выполнено ${failed.length}: ${[...new Set(failed)].slice(0, 2).join("; ")}` : undefined,
    });
    onClose();
    onDone();
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Групповой перевод"
      description={`Будет создано ${ids.length} записей о перемещении. Животные, уже находящиеся в выбранной группе или выбывшие, будут пропущены.`}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={!group || busy}>
            Перевести
          </button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="В группу *">
          <select className="input" value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">Выберите группу</option>
            {dicts?.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Дата перевода">
          <input type="date" className="input" max={todayISO()} value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="Причина" className="sm:col-span-2">
          <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Например: плановый перевод" />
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
