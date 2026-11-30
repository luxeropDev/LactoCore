"use client";

import { ArrowLeft, ArrowLeftRight, Baby, Dna, FileDown, HeartPulse, Milk, MoreHorizontal, Pencil, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, use, useEffect, useRef, useState } from "react";
import { CalvingDialog, InseminationDialog, MilkDialog, MovementDialog, VetDialog } from "@/components/forms/EventForms";
import { EditAnimalDialog } from "@/components/passport/EditAnimal";
import { GenealogyTab } from "@/components/passport/Genealogy";
import { MLTab } from "@/components/passport/MLTab";
import { CalvingsTab, DocumentsTab, HealthTab, HistoryTab, MovementsTab, OverviewTab, ProductivityTab, ReproductionTab } from "@/components/passport/PassportTabs";
import { InzhBadge, Pill, StatusPill } from "@/components/ui/Badges";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { blobUrl, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import type { Passport } from "@/components/passport/types";
import { useI18n, tData } from "@/i18n";

type Tab = "overview" | "history" | "reproduction" | "calvings" | "productivity" | "health" | "movements" | "pedigree" | "ml" | "documents";

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[11.5px] text-ink-3">{label}</div>
      <div className="mt-0.5 truncate text-[13.5px] font-medium">{children}</div>
    </div>
  );
}

function PassportInner({ id }: { id: string }) {
  const { t } = useI18n();
  const sp = useSearchParams();
  const router = useRouter();
  const { can } = useAuth();
  const toast = useToast();
  const tab = (sp.get("tab") as Tab) || "overview";
  const { data: p, error, reload } = useApi<Passport>(`/api/animals/${id}`);
  const [qr, setQr] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "ins" | "calving" | "milk" | "move" | "vet" | "edit">(null);
  const [menu, setMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let url: string | null = null;
    blobUrl(`/api/animals/${id}/qr.png`)
      .then((u) => setQr((url = u)))
      .catch(() => setQr(null));
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [id]);
  useEffect(() => {
    const h = (e: MouseEvent) => !menuRef.current?.contains(e.target as Node) && setMenu(false);
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);

  const setTab = (t: Tab) => router.replace(`/animals/${id}${t === "overview" ? "" : `?tab=${t}`}`, { scroll: false });
  const refresh = () => {
    reload();
    setVersion((v) => v + 1);
  };
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!p)
    return (
      <div className="space-y-4">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-[190px] rounded-[var(--r-xl)]" />
        <Skeleton className="h-10" />
        <Skeleton className="h-[360px] rounded-[var(--r-xl)]" />
      </div>
    );
  const active = p.status === "active";
  const female = p.sex !== "M";
  const actions = [
    { key: "ins", label: t("Осеменение"), icon: Dna, show: active && female && can("reproduction:write") },
    { key: "calving", label: t("Отёл"), icon: Baby, show: active && female && can("calvings:write") },
    { key: "milk", label: t("Контрольная дойка"), icon: Milk, show: active && female && can("productivity:write") },
    { key: "move", label: t("Перевод"), icon: ArrowLeftRight, show: active && can("movements:write") },
    { key: "vet", label: t("Ветзапись"), icon: HeartPulse, show: active && can("veterinary:write") },
    { key: "edit", label: t("Изменить данные"), icon: Pencil, show: can("animals:write") },
  ].filter((a) => a.show);
  const restriction = p.active_restrictions[0];
  const invHistory = p.identifiers.filter((i) => i.type === "inventory");

  return (
    <div className="anim-fade-up">
      <button onClick={() => (window.history.length > 1 ? router.back() : router.push("/animals"))} className="mb-3 inline-flex items-center gap-1.5 text-[13px] text-ink-2 hover:text-ink">
        <ArrowLeft size={14} />{" "}{t("Назад")}
      </button>

      <section className="card overflow-hidden">
        <div className="flex flex-col gap-6 p-5 sm:p-6 lg:flex-row">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="eyebrow">{t("Цифровой паспорт")}</span>
              <StatusPill status={p.status} label={tData(p.status_label)} />
              <InzhBadge status={p.inzh_status} />
              {p.needs_review && <Pill tone="warn">{t("Требует проверки")}</Pill>}
            </div>
            <h1 className="page-title mt-2">{p.name || t("Без клички")}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px] text-ink-2">
              <span className="tnum font-mono">{p.inzh || p.inzh_raw || t("ИНЖ не указан")}</span>
              <span className="text-ink-3">·</span>
              <span className="tnum">
                {t("инв. №")}{" "}<span className="font-semibold text-ink">{p.inventory_number}</span>
              </span>
              {invHistory.length > 1 && (
                <span className="text-[12.5px] text-ink-3" title={invHistory.map((i) => `${i.value}: ${fmtDate(i.valid_from)} – ${fmtDate(i.valid_to)}`).join("\n")}>
                  {t("(ранее: {v})", { v: invHistory.filter((i) => !i.is_current).map((i) => i.value).join(", ") })}
                </span>
              )}
            </div>
            <div className="mt-5 grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
              <Meta label={t("Порода")}>{p.breed || "—"}</Meta>
              <Meta label={t("Пол")}>{tData(p.sex_label)}</Meta>
              <Meta label={t("Дата рождения")}>{fmtDate(p.birth_date)}</Meta>
              <Meta label={t("Возраст")}>{p.age || "—"}</Meta>
              <Meta label={t("Группа")}>{p.group || "—"}</Meta>
              <Meta label={t("Происхождение")}>{tData(p.origin_label) || "—"}</Meta>
              <Meta label={t("Репродуктивный статус")}>{p.reproductive_state?.label || "—"}</Meta>
              <Meta label={p.departure_date ? t("Дата выбытия") : t("Замечаний по данным")}>{p.departure_date ? fmtDate(p.departure_date) : p.alerts.length || t("нет")}</Meta>
            </div>
          </div>
          <div className="flex shrink-0 flex-row items-start gap-4 lg:flex-col lg:items-end">
            <button onClick={() => setTab("documents")} className="rounded-2xl bg-white p-2 ring-1 ring-line transition-opacity hover:opacity-90" title={t("QR-код паспорта (белый фон нужен для сканирования)")}>
              {/* eslint-disable-next-line @next/next/no-img-element -- QR is an in-memory blob URL from an authenticated request; next/image cannot optimise it */}
              {qr ? <img src={qr} alt={t("QR-код паспорта")} className="size-[104px]" /> : <div className="skeleton size-[104px]" />}
            </button>
            <div className="flex flex-wrap gap-2 lg:justify-end">
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => download(`/api/animals/${id}/passport.pdf`, "passport.pdf").catch((e) => toast({ kind: "error", title: t("Ошибка PDF"), text: e.message }))}
              >
                <FileDown size={14} /> PDF
              </button>
              {actions.length > 0 && (
                <div className="relative" ref={menuRef}>
                  <button className="btn btn-primary btn-sm" onClick={() => setMenu((m) => !m)} aria-expanded={menu}>
                    {t("Действия")}{" "}<MoreHorizontal size={14} />
                  </button>
                  {menu && (
                    <div className="popover anim-pop absolute right-0 z-30 mt-1.5 w-56 p-1.5">
                      {actions.map((a) => (
                        <button
                          key={a.key}
                          onClick={() => {
                            setMenu(false);
                            setDialog(a.key as typeof dialog);
                          }}
                          className="flex w-full items-center gap-2.5 rounded-[10px] px-2.5 py-2 text-left text-[13.5px] hover:bg-fill"
                        >
                          <a.icon size={15} className="text-ink-3" />
                          {a.label}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
        {restriction && (
          <div className="flex items-center gap-3 border-t border-warn/25 bg-warn-soft px-6 py-3 text-[13.5px]">
            <ShieldAlert size={18} className="shrink-0 text-warn" />
            <div className="min-w-0 flex-1">
              <span className="font-semibold text-warn">{t("Молоко не направлять в общий сбор.")}</span>{" "}
              <span className="text-ink-2">
                {t("{medication} · с {start_date}", { medication: restriction.medication, start_date: fmtDate(restriction.start_date) })}{" "}{restriction.end_date ? t("по {end_date}", { end_date: fmtDate(restriction.end_date) }) : t("срок не подтверждён — до решения ветврача")} · {restriction.created_by}
              </span>
            </div>
            <Link href="/milk-safety" className="btn btn-ghost btn-sm shrink-0">
              {t("Подробнее")}
            </Link>
          </div>
        )}
      </section>

      <Tabs
        className="mt-5"
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "overview", label: t("Обзор") },
          { value: "history", label: t("История") },
          { value: "reproduction", label: t("Воспроизводство"), count: p.counts.inseminations, hidden: !can("reproduction:read") || p.sex === "M" },
          { value: "calvings", label: t("Отёлы"), count: p.counts.calvings, hidden: !can("calvings:read") || p.sex === "M" },
          { value: "productivity", label: t("Продуктивность"), count: p.counts.milk_tests, hidden: !can("productivity:read") || p.sex === "M" },
          { value: "health", label: t("Здоровье"), count: p.counts.vet_records },
          { value: "movements", label: t("Перемещения"), count: p.counts.movements },
          { value: "pedigree", label: t("Генеалогия"), hidden: !can("pedigree:read") },
          { value: "ml", label: t("ML-анализ"), hidden: !can("ml:read") || p.sex === "M" },
          { value: "documents", label: t("Документы") },
        ]}
      />
      <div className="mt-5" key={`${tab}-${version}`}>
        {tab === "overview" && <OverviewTab p={p} onTab={setTab} />}
        {tab === "history" && <HistoryTab id={id} />}
        {tab === "reproduction" && <ReproductionTab id={id} canWrite={active && can("reproduction:write")} onAdd={() => setDialog("ins")} onChanged={refresh} />}
        {tab === "calvings" && <CalvingsTab id={id} canWrite={active && can("calvings:write")} onAdd={() => setDialog("calving")} />}
        {tab === "productivity" && <ProductivityTab id={id} canWrite={active && can("productivity:write")} onAdd={() => setDialog("milk")} />}
        {tab === "health" && <HealthTab p={p} onChanged={refresh} />}
        {tab === "movements" && <MovementsTab id={id} canWrite={active && can("movements:write")} onAdd={() => setDialog("move")} />}
        {tab === "pedigree" && <GenealogyTab id={id} />}
        {tab === "ml" && <MLTab id={id} />}
        {tab === "documents" && <DocumentsTab p={p} qr={qr} />}
      </div>

      <InseminationDialog open={dialog === "ins"} onClose={() => setDialog(null)} onSaved={refresh} animal={p} />
      <CalvingDialog open={dialog === "calving"} onClose={() => setDialog(null)} onSaved={refresh} animal={p} />
      <MilkDialog open={dialog === "milk"} onClose={() => setDialog(null)} onSaved={refresh} animal={p} />
      <MovementDialog open={dialog === "move"} onClose={() => setDialog(null)} onSaved={refresh} animal={p} />
      <VetDialog open={dialog === "vet"} onClose={() => setDialog(null)} onSaved={refresh} animal={p} />
      <EditAnimalDialog open={dialog === "edit"} onClose={() => setDialog(null)} onSaved={refresh} p={p} />
    </div>
  );
}

export default function PassportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <Suspense>
      <PassportInner id={id} />
    </Suspense>
  );
}
