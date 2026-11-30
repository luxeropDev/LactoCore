"use client";

import Link from "next/link";
import { useI18n } from "@/i18n";

export default function NotFound() {
  const { t } = useI18n();
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3 text-center">
      <div className="tnum text-[56px] font-semibold tracking-tight text-ink-3">404</div>
      <div className="text-[15px] font-medium">{t("Страница не найдена")}</div>
      <Link href="/dashboard" className="btn btn-secondary mt-2">
        {t("На главную")}
      </Link>
    </div>
  );
}
