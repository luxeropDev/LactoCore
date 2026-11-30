"use client";

import { FileDown, FileSpreadsheet, FileText } from "lucide-react";
import { useState } from "react";
import { AnimalPicker } from "@/components/ui/AnimalPicker";
import { PageHeader } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { RegistryRow } from "@/lib/types";
import { useI18n, msg } from "@/i18n";

const REPORTS = [
  { key: "herd", title: msg("Структура стада"), text: msg("Поголовье по технологическим группам и статусам, ключевые показатели."), perm: ["reports:read"] },
  { key: "productivity", title: msg("Продуктивность"), text: msg("Средний удой, жир, белок, СОМК и доля проб с СОМК > 200 по месяцам."), perm: ["reports:read", "productivity:read"] },
  { key: "veterinary", title: msg("Ветеринарный отчёт"), text: msg("Частые диагнозы и распределение случаев по категориям."), perm: ["reports:read", "veterinary:read"] },
  { key: "screening", title: msg("Скрининг вымени (XAI)"), text: msg("Животные с повышенным баллом скрининга и объяснение каждого балла."), perm: ["reports:read", "productivity:read"] },
  { key: "data-quality", title: msg("Качество данных"), text: msg("Открытые замечания по категориям и типам проблем."), perm: ["reports:read", "quality:read"] },
];

export default function ReportsPage() {
  const { t } = useI18n();
  const { can } = useAuth();
  const toast = useToast();
  const [animal, setAnimal] = useState<RegistryRow | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const get = async (key: string, path: string, fmt: string, query?: Record<string, string>) => {
    setBusy(key + fmt);
    try {
      await download(path, `${key}.${fmt}`, { fmt, ...query });
    } catch (e) {
      toast({ kind: "error", title: t("Отчёт не сформирован"), text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="anim-fade-up">
      <PageHeader title={t("Отчёты")} description={t("Печатные сводки и выгрузки. Содержимое формируется из базы данных в момент запроса и зависит от прав вашей роли.")} />
      <section className="card card-pad mb-4">
        <div className="flex flex-wrap items-end gap-4">
          <div className="min-w-[280px] flex-1">
            <div className="flex items-center gap-2">
              <FileText size={16} className="text-accent" />
              <h3 className="section-title">{t("Паспорт животного (PDF)")}</h3>
            </div>
            <p className="mt-1 mb-3 text-[12.5px] text-ink-2">{t("Идентификация, происхождение, родители, воспроизводство, отёлы, продуктивность, ветеринария, перемещения и QR-код.")}</p>
            <AnimalPicker value={animal} onChange={setAnimal} activeOnly={false} />
          </div>
          <button className="btn btn-primary" disabled={!animal || busy === "passport"} onClick={() => animal && get("passport", `/api/animals/${animal.id}/passport.pdf`, "pdf")}>
            <FileDown size={15} />{" "}{t("Сформировать PDF")}
          </button>
        </div>
      </section>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {REPORTS.filter((r) => r.perm.every(can)).map((r) => (
          <section key={r.key} className="card card-pad flex flex-col">
            <h3 className="section-title">{t(r.title)}</h3>
            <p className="mt-1 flex-1 text-[13px] text-ink-2">{t(r.text)}</p>
            <div className="mt-4 flex gap-2">
              <button className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => get(r.key, `/api/reports/${r.key}`, "pdf")}>
                <FileDown size={14} /> PDF
              </button>
              <button className="btn btn-secondary btn-sm" disabled={!!busy} onClick={() => get(r.key, `/api/reports/${r.key}`, "xlsx")}>
                <FileSpreadsheet size={14} /> Excel
              </button>
            </div>
          </section>
        ))}
        {can("export:run") && (
          <section className="card card-pad flex flex-col">
            <h3 className="section-title">{t("Реестр животных")}</h3>
            <p className="mt-1 flex-1 text-[13px] text-ink-2">{t("Полная выгрузка реестра со статусами, группами и количеством открытых замечаний.")}</p>
            <div className="mt-4 flex gap-2">
              <button className="btn btn-secondary btn-sm" onClick={() => get("registry", "/api/animals/export", "xlsx", { status: "active" })}>
                <FileSpreadsheet size={14} />{" "}{t("Активные")}
              </button>
              <button className="btn btn-secondary btn-sm" onClick={() => get("registry", "/api/animals/export", "xlsx")}>
                <FileSpreadsheet size={14} />{" "}{t("Все")}
              </button>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
