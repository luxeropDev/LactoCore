"use client";

import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { cx } from "@/lib/format";
import { useI18n } from "@/i18n";

export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  width = 560,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: number;
}) {
  const { t } = useI18n();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    setTimeout(() => ref.current?.querySelector<HTMLElement>("input,select,textarea,button:not([data-close])")?.focus(), 30);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      prev?.focus?.();
    };
  }, [open, onClose]);
  if (!open || typeof document === "undefined") return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-6" role="dialog" aria-modal="true" aria-label={title}>
      <div className="anim-fade absolute inset-0 bg-black/50 backdrop-blur-[3px]" onClick={onClose} />
      <div
        ref={ref}
        style={{ maxWidth: width }}
        className="anim-pop relative flex max-h-[92vh] w-full flex-col overflow-hidden rounded-t-[var(--r-2xl)] border border-line bg-surface-2 shadow-lg sm:rounded-[var(--r-2xl)]"
      >
        <div className="flex items-start justify-between gap-4 px-6 pt-6 pb-3">
          <div>
            <h2 className="text-[17px] font-semibold tracking-tight">{title}</h2>
            {description && <div className="mt-1 text-[13px] text-ink-2">{description}</div>}
          </div>
          <button data-close className="btn btn-ghost btn-sm btn-icon -mr-2" onClick={onClose} aria-label={t("Закрыть")}>
            <X size={16} />
          </button>
        </div>
        <div className="scroll-thin overflow-y-auto px-6 pb-5">{children}</div>
        {footer && <div className="flex items-center justify-end gap-2 border-t border-line-soft px-6 py-4">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function Field({ label, error, hint, children, className }: { label: string; error?: string; hint?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <label className={cx("block", className)}>
      <span className="label">{label}</span>
      {children}
      {error ? <span className="mt-1.5 block text-[12px] text-crit">{error}</span> : hint ? <span className="mt-1.5 block text-[12px] text-ink-3">{hint}</span> : null}
    </label>
  );
}
