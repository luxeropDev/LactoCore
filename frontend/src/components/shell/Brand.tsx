import { useI18n } from "@/i18n";
/** LactoCore mark: a livestock ear tag with an ID stroke. */
export function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect x="1" y="1" width="30" height="30" rx="9" fill="var(--accent)" />
      <rect x="1.5" y="1.5" width="29" height="29" rx="8.5" fill="none" stroke="#fff" strokeOpacity=".18" />
      <path d="M16 6.5c3.6 0 6.5 2.6 6.5 6v9.2a3.8 3.8 0 0 1-3.8 3.8h-5.4a3.8 3.8 0 0 1-3.8-3.8V12.5c0-3.4 2.9-6 6.5-6Z" fill="var(--accent-ink)" opacity=".96" />
      <circle cx="16" cy="11.2" r="1.7" fill="var(--accent)" />
      <path d="M13 17.2h6M13 20.4h4" stroke="var(--accent)" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

export function Brand({ collapsed }: { collapsed?: boolean }) {
  const { t } = useI18n();
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark />
      {!collapsed && (
        <div className="leading-tight">
          <div className="text-[15px] font-semibold tracking-[-0.02em]">LactoCore</div>
          <div className="text-[11px] text-ink-3">{t("Цифровой паспорт КРС")}</div>
        </div>
      )}
    </div>
  );
}
