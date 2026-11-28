"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { cx } from "@/lib/format";

export function Tabs<T extends string>({
  value,
  onChange,
  tabs,
  className,
}: {
  value: T;
  onChange: (v: T) => void;
  tabs: { value: T; label: string; count?: number | null; hidden?: boolean }[];
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [ind, setInd] = useState({ left: 0, width: 0 });
  useLayoutEffect(() => {
    const el = ref.current?.querySelector<HTMLButtonElement>(`[data-v="${value}"]`);
    if (el) {
      setInd({ left: el.offsetLeft, width: el.offsetWidth });
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }, [value, tabs.length]);
  return (
    <div ref={ref} role="tablist" className={cx("scroll-thin relative flex gap-1 overflow-x-auto border-b border-line-soft", className)}>
      {tabs
        .filter((t) => !t.hidden)
        .map((t) => (
          <button
            key={t.value}
            data-v={t.value}
            role="tab"
            aria-selected={value === t.value}
            tabIndex={value === t.value ? 0 : -1}
            onClick={() => onChange(t.value)}
            onKeyDown={(e) => {
              if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
              const vis = tabs.filter((x) => !x.hidden);
              const i = vis.findIndex((x) => x.value === t.value);
              const next = vis[(i + (e.key === "ArrowRight" ? 1 : vis.length - 1)) % vis.length];
              onChange(next.value);
              ref.current?.querySelector<HTMLButtonElement>(`[data-v="${next.value}"]`)?.focus();
            }}
            className={cx(
              "relative flex h-10 shrink-0 items-center gap-1.5 rounded-t-[10px] px-3 text-[13.5px] font-medium transition-colors",
              value === t.value ? "text-ink" : "text-ink-2 hover:text-ink",
            )}
          >
            {t.label}
            {t.count != null && <span className="tnum rounded-full bg-fill px-1.5 text-[11px] text-ink-3">{t.count}</span>}
          </button>
        ))}
      <span className="absolute bottom-[-1px] h-[2px] rounded-full bg-ink transition-all duration-200 ease-out" style={{ left: ind.left + 8, width: Math.max(0, ind.width - 16) }} />
    </div>
  );
}
