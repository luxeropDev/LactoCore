"use client";

import { BadgeCheck, Lock, XCircle } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { BrandMark } from "@/components/shell/Brand";
import { useI18n } from "@/i18n";
import { fmtDate } from "@/lib/format";

type Verify = { valid: boolean; farm: string; inzh_masked: string | null; breed: string | null; sex: string | null; birth_year: number | null; status: string; checked_at: string; animal_id: number };

export default function VerifyPage({ params }: { params: Promise<{ token: string }> }) {
  const { t } = useI18n();
  const { token } = use(params);
  const [data, setData] = useState<Verify | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    fetch(`/api/public/verify/${encodeURIComponent(token)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setData)
      .catch(() => setFailed(true));
  }, [token]);
  return (
    <div className="flex min-h-screen items-center justify-center px-5 py-10">
      <div className="anim-fade-up w-full max-w-[420px]">
        <div className="mb-6 flex items-center justify-center gap-2.5">
          <BrandMark />
          <span className="text-[15px] font-semibold">{t("LactoCore · проверка паспорта")}</span>
        </div>
        <div className="card overflow-hidden">
          {failed ? (
            <div className="p-8 text-center">
              <XCircle className="mx-auto text-crit" size={36} />
              <div className="mt-3 text-[17px] font-semibold">{t("Паспорт не найден")}</div>
              <p className="mt-1 text-[13px] text-ink-2">{t("QR-код недействителен или животное удалено из реестра.")}</p>
            </div>
          ) : !data ? (
            <div className="space-y-3 p-8">
              <div className="skeleton mx-auto h-9 w-9 rounded-full" />
              <div className="skeleton mx-auto h-4 w-40" />
              <div className="skeleton h-24 w-full" />
            </div>
          ) : (
            <>
              <div className="bg-accent-soft p-6 text-center">
                <BadgeCheck className="mx-auto text-accent" size={36} />
                <div className="mt-2 text-[17px] font-semibold text-accent-soft-ink">{t("Паспорт подтверждён")}</div>
                <div className="text-[12.5px] text-accent-soft-ink/80">{data.farm}</div>
              </div>
              <dl className="divide-y divide-line text-[14px]">
                {[
                  [t("ИНЖ"), data.inzh_masked || "—"],
                  [t("Порода"), data.breed || "—"],
                  [t("Пол"), data.sex || "—"],
                  [t("Год рождения"), data.birth_year || "—"],
                  [t("Статус"), data.status],
                  [t("Проверено"), fmtDate(data.checked_at)],
                ].map(([k, v]) => (
                  <div key={k as string} className="flex justify-between px-6 py-3">
                    <dt className="text-ink-2">{k}</dt>
                    <dd className="tnum font-medium">{v}</dd>
                  </div>
                ))}
              </dl>
              <div className="border-t border-line bg-surface-2 p-5">
                <p className="flex gap-2 text-[12px] text-ink-3">
                  <Lock size={14} className="mt-0.5 shrink-0" />
                  {t("Публичная страница содержит ограниченный набор данных. Ветеринарные сведения, сотрудники и полная история доступны только авторизованным пользователям.")}
                </p>
                <Link href={`/animals/${data.animal_id}`} className="btn btn-secondary mt-4 w-full">
                  {t("Открыть полный паспорт (вход)")}
                </Link>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
