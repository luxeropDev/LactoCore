"use client";

import { ArrowRight, QrCode, ScanLine, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { InzhBadge, StatusPill } from "@/components/ui/Badges";
import { PageHeader, Skeleton } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { api } from "@/lib/api";
import type { Page, RegistryRow } from "@/lib/types";
import { useI18n } from "@/i18n";

export default function PassportsPage() {
  const { t } = useI18n();
  const router = useRouter();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<RegistryRow[] | null>(null);
  const [token, setToken] = useState("");
  const review = useApi<Page<RegistryRow>>("/api/animals?status=active&alerts=true&sort=alerts&order=desc&page_size=6");
  const restricted = useApi<Page<RegistryRow>>("/api/animals?restricted=true&page_size=6");
  useEffect(() => {
    if (!q.trim()) return setRes(null);
    const t = setTimeout(async () => setRes(await api<RegistryRow[]>("/api/animals/lookup", { query: { q, limit: 12 } })), 200);
    return () => clearTimeout(t);
  }, [q]);
  const Row = ({ a }: { a: RegistryRow }) => (
    <Link href={`/animals/${a.id}`} className="group flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-hover">
      <span className="tnum w-14 font-semibold">№ {a.inventory_number}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13.5px] font-medium">{a.name || t("без клички")}</span>
        <span className="block truncate text-[12px] text-ink-3">
          {a.inzh || a.inzh_raw || t("ИНЖ не указан")} · {a.group || "—"}
        </span>
      </span>
      <InzhBadge status={a.inzh_status} />
      <StatusPill status={a.status} />
      <ArrowRight size={14} className="text-ink-3 opacity-0 group-hover:opacity-100" />
    </Link>
  );
  return (
    <div className="anim-fade-up">
      <PageHeader title={t("Цифровые паспорта")} description={t("Быстрый доступ к паспорту животного: по номеру, ИНЖ, кличке или QR-коду.")} />
      <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
        <section className="card card-pad">
          <div className="relative">
            <ScanLine size={18} className="absolute top-1/2 left-4 -translate-y-1/2 text-ink-3" />
            <input autoFocus className="input h-12 pl-11 text-[15px]" placeholder={t("Инвентарный №, ИНЖ или кличка")} value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <div className="mt-3">
            {res === null ? (
              <p className="px-1 py-6 text-center text-[13px] text-ink-3">{t("Начните вводить номер. Поиск учитывает исторические инвентарные номера и некорректно записанные ИНЖ.")}</p>
            ) : res.length === 0 ? (
              <p className="py-6 text-center text-[13px] text-ink-3">{t("Ничего не найдено")}</p>
            ) : (
              res.map((a) => <Row key={a.id} a={a} />)
            )}
          </div>
        </section>
        <section className="card card-pad">
          <div className="flex items-center gap-2">
            <QrCode size={16} className="text-accent" />
            <h3 className="section-title">{t("QR-код паспорта")}</h3>
          </div>
          <p className="mt-2 text-[12.5px] text-ink-2">{t("Отсканируйте QR-код камерой телефона — откроется страница проверки. Или вставьте ссылку/код:")}</p>
          <form
            className="mt-3 flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const m = /([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/i.exec(token);
              if (m) router.push(`/verify/${m[1]}`);
            }}
          >
            <input className="input" placeholder="…/verify/xxxxxxxx-…" value={token} onChange={(e) => setToken(e.target.value)} />
            <button className="btn btn-secondary">{t("Открыть")}</button>
          </form>
        </section>
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <section className="card p-2">
          <div className="px-3 pt-3 pb-2">
            <h3 className="section-title">{t("Паспорта с замечаниями")}</h3>
            <p className="text-[12.5px] text-ink-3">{t("Наиболее серьёзные открытые проблемы данных")}</p>
          </div>
          {review.data ? review.data.items.map((a) => <Row key={a.id} a={a} />) : <Skeleton className="m-3 h-40" />}
        </section>
        <section className="card p-2">
          <div className="flex items-center gap-2 px-3 pt-3 pb-2">
            <ShieldAlert size={15} className="text-warn" />
            <h3 className="section-title">{t("С ограничением на молоко")}</h3>
          </div>
          {restricted.data ? restricted.data.items.length ? restricted.data.items.map((a) => <Row key={a.id} a={a} />) : <p className="px-3 pb-4 text-[13px] text-ink-3">{t("Нет действующих ограничений")}</p> : <Skeleton className="m-3 h-40" />}
        </section>
      </div>
    </div>
  );
}
