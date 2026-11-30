"use client";

import { Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cx } from "@/lib/format";
import type { RegistryRow } from "@/lib/types";
import { StatusPill } from "./Badges";
import { useI18n } from "@/i18n";

/** Async combobox to pick an animal by inventory number, INZh or name. */
export function AnimalPicker({
  value,
  onChange,
  activeOnly = true,
  invalid,
  placeholder,
}: {
  value: RegistryRow | null;
  onChange: (a: RegistryRow | null) => void;
  activeOnly?: boolean;
  invalid?: boolean;
  placeholder?: string;
}) {
  const { t } = useI18n();
  placeholder ??= t("Инв. №, ИНЖ или кличка");
  const [q, setQ] = useState("");
  const [items, setItems] = useState<RegistryRow[]>([]);
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!q.trim()) {
      setItems([]);
      return;
    }
    const t = setTimeout(async () => {
      try {
        setItems(await api<RegistryRow[]>("/api/animals/lookup", { query: { q, active_only: activeOnly, limit: 8 } }));
        setHi(0);
      } catch {
        setItems([]);
      }
    }, 180);
    return () => clearTimeout(t);
  }, [q, activeOnly]);

  useEffect(() => {
    const h = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);

  if (value)
    return (
      <div className="flex h-9 items-center justify-between gap-2 rounded-[var(--r-md)] border border-line-soft bg-fill px-3 text-[13.5px]">
        <span className="truncate">
          <span className="tnum font-medium">№ {value.inventory_number}</span>
          <span className="text-ink-2"> · {value.name || t("без клички")} · {value.group || "—"}</span>
        </span>
        <button type="button" className="text-ink-3 hover:text-ink" onClick={() => onChange(null)} aria-label={t("Сбросить")}>
          <X size={14} />
        </button>
      </div>
    );

  return (
    <div className="relative" ref={box}>
      <Search size={14} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
      <input
        className="input pl-8"
        value={q}
        aria-invalid={invalid}
        placeholder={placeholder}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setHi((h) => Math.min(h + 1, items.length - 1));
          if (e.key === "ArrowUp") setHi((h) => Math.max(h - 1, 0));
          if (e.key === "Enter" && items[hi]) {
            e.preventDefault();
            onChange(items[hi]);
            setOpen(false);
          }
        }}
      />
      {open && items.length > 0 && (
        <div className="popover anim-pop absolute z-20 mt-1.5 w-full overflow-hidden p-1">
          {items.map((a, i) => (
            <button
              type="button"
              key={a.id}
              onMouseEnter={() => setHi(i)}
              onClick={() => {
                onChange(a);
                setOpen(false);
              }}
              className={cx("flex w-full items-center justify-between gap-3 rounded-[10px] px-2.5 py-2 text-left text-[13px]", i === hi && "bg-fill")}
            >
              <span className="min-w-0">
                <span className="tnum font-medium">№ {a.inventory_number}</span> <span className="text-ink-2">{a.name || t("без клички")}</span>
                <span className="block truncate text-[11.5px] text-ink-3">
                  {a.inzh || a.inzh_raw || t("ИНЖ не указан")} · {a.group || "—"} · {a.age || ""}
                </span>
              </span>
              <StatusPill status={a.status} />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
