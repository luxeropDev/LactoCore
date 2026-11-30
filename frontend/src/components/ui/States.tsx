import { AlertTriangle, Inbox, Lock } from "lucide-react";
import Link from "next/link";
import { cx } from "@/lib/format";
import { useI18n } from "@/i18n";

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton", className)} />;
}

export function Empty({ title, text, action, icon }: { title: string; text?: React.ReactNode; action?: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <div className="mb-3 flex size-10 items-center justify-center rounded-xl bg-fill text-ink-3">{icon || <Inbox size={18} />}</div>
      <div className="text-[14px] font-semibold">{title}</div>
      {text && <div className="mt-1 max-w-md text-[13px] leading-relaxed text-ink-2">{text}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, retry }: { error: { status?: number; message: string }; retry?: () => void }) {
  const { t } = useI18n();
  if (error.status === 403)
    return <Empty icon={<Lock size={20} />} title={t("Нет доступа")} text={t("Этот раздел недоступен для вашей роли. Права проверяются на сервере.")} />;
  return (
    <Empty
      icon={<AlertTriangle size={20} />}
      title={t("Не удалось загрузить данные")}
      text={error.message}
      action={
        retry && (
          <button className="btn btn-secondary btn-sm" onClick={retry}>
            {t("Повторить")}
          </button>
        )
      }
    />
  );
}

export function PageHeader({ title, description, actions, eyebrow }: { title: string; description?: React.ReactNode; actions?: React.ReactNode; eyebrow?: string }) {
  return (
    <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {eyebrow && <div className="eyebrow mb-2">{eyebrow}</div>}
        <h1 className="page-title">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-[14px] leading-relaxed text-ink-2">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({
  label,
  value,
  hint,
  tone,
  icon,
  href,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  tone?: "warn" | "crit" | "ok";
  icon?: React.ReactNode;
  href?: string;
}) {
  const inner = (
    <>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] font-medium text-ink-2">{label}</span>
        {icon && <span className="text-ink-3">{icon}</span>}
      </div>
      <div className={cx("tnum mt-3 text-[28px] leading-none font-semibold tracking-[-0.025em]", tone === "crit" && "text-crit", tone === "warn" && "text-warn", tone === "ok" && "text-ok")}>
        {value}
      </div>
      {hint && <div className="mt-2.5 text-[12.5px] leading-snug text-ink-3">{hint}</div>}
    </>
  );
  const cls = cx("card card-pad block transition-colors duration-200", href && "hover:bg-surface-2");
  return href ? (
    <Link href={href} className={cls}>
      {inner}
    </Link>
  ) : (
    <div className={cls}>{inner}</div>
  );
}

export function Seg<T extends string>({
  value,
  onChange,
  options,
  className,
  ariaLabel,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string }[];
  className?: string;
  ariaLabel?: string;
}) {
  return (
    <div className={cx("seg", className)} role="group" aria-label={ariaLabel}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const { t, locale } = useI18n();
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total ? (page - 1) * pageSize + 1 : 0;
  const to = Math.min(total, page * pageSize);
  return (
    <div className="flex items-center justify-between gap-3 border-t border-line-soft px-4 py-2.5 text-[12.5px] text-ink-2">
      <span className="tnum">
        {t("{from}–{to} из {total}", { from: from.toLocaleString(locale), to: to.toLocaleString(locale), total: total.toLocaleString(locale) })}
      </span>
      <div className="flex items-center gap-1">
        <button className="btn btn-ghost btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          {t("Назад")}
        </button>
        <span className="tnum px-2">
          {page} / {pages}
        </span>
        <button className="btn btn-ghost btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          {t("Вперёд")}
        </button>
      </div>
    </div>
  );
}
