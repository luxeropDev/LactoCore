"use client";

import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { createContext, useCallback, useContext, useState } from "react";
import { cx } from "@/lib/format";
import { useI18n } from "@/i18n";

type Toast = { id: number; kind: "success" | "error" | "info"; title: string; text?: string };
const Ctx = createContext<(t: Omit<Toast, "id">) => void>(() => {});

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const { t } = useI18n();
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x.slice(-3), { ...t, id }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), t.kind === "error" ? 7000 : 4200);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed right-4 bottom-4 z-[60] flex w-[360px] max-w-[calc(100vw-2rem)] flex-col gap-2" aria-live="polite">
        {items.map((it) => (
          <div key={it.id} className="popover anim-pop pointer-events-auto flex gap-3 p-3.5">
            {it.kind === "success" ? (
              <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-ok" />
            ) : it.kind === "error" ? (
              <AlertCircle size={18} className="mt-0.5 shrink-0 text-crit" />
            ) : (
              <Info size={18} className="mt-0.5 shrink-0 text-info" />
            )}
            <div className="min-w-0 flex-1">
              <div className={cx("text-[13.5px] font-semibold")}>{it.title}</div>
              {it.text && <div className="mt-0.5 text-[12.5px] text-ink-2">{it.text}</div>}
            </div>
            <button className="text-ink-3 hover:text-ink" onClick={() => setItems((x) => x.filter((i) => i.id !== it.id))} aria-label={t("Закрыть")}>
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  return useContext(Ctx);
}
