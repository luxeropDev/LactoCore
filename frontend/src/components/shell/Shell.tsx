"use client";

import {
  Bell,
  ChevronsLeft,
  ChevronsRight,
  LayoutDashboard,
  Menu,
  Moon,
  Plus,
  Search,
  Sparkles,
  Sun,
  SunMoon,
  TableProperties,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useApi } from "@/hooks/useApi";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, plural } from "@/lib/format";
import { THEME_LABELS, useTheme } from "@/lib/theme";
import type { RegistryRow } from "@/lib/types";
import { StatusPill } from "../ui/Badges";
import { Brand } from "./Brand";
import { InitBanner } from "./InitBanner";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { NAV } from "./nav";
import { useI18n } from "@/i18n";

function Sidebar({ collapsed, onToggle, onNavigate }: { collapsed: boolean; onToggle?: () => void; onNavigate?: () => void }) {
  const { t } = useI18n();
  const path = usePathname();
  const { can } = useAuth();
  return (
    <nav className="flex h-full flex-col" aria-label={t("Основная навигация")}>
      <div className={cx("flex h-16 items-center", collapsed ? "justify-center" : "justify-between px-5")}>
        <Link href="/dashboard" onClick={onNavigate}>
          <Brand collapsed={collapsed} />
        </Link>
      </div>
      <div className="scroll-thin flex-1 overflow-y-auto px-3 pb-3">
        {NAV.map((g) => {
          const items = g.items.filter((i) => !i.perm || can(i.perm));
          if (!items.length) return null;
          return (
            <div key={g.label} className="mt-4 first:mt-2">
              {!collapsed && <div className="mb-1 px-3 text-[11.5px] font-medium text-ink-3">{t(g.label)}</div>}
              <ul className="space-y-px">
                {items.map((i) => {
                  const active = path === i.href || path.startsWith(i.href + "/");
                  return (
                    <li key={i.href}>
                      <Link
                        href={i.href}
                        onClick={onNavigate}
                        title={collapsed ? t(i.label) : undefined}
                        aria-current={active ? "page" : undefined}
                        className={cx(
                          "group flex h-[34px] items-center gap-2.5 rounded-xl text-[13.5px] transition-colors duration-150",
                          collapsed ? "justify-center" : "px-3",
                          active ? "bg-fill-strong font-medium text-ink" : "text-ink-2 hover:bg-fill hover:text-ink",
                        )}
                      >
                        <i.icon size={16} strokeWidth={1.8} className={cx("shrink-0", active ? "text-ink" : "text-ink-3 group-hover:text-ink-2")} />
                        {!collapsed && <span className="truncate">{t(i.label)}</span>}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </div>
      {onToggle && (
        <div className="border-t border-line-soft p-3">
          <button className={cx("btn btn-ghost btn-sm w-full", collapsed ? "btn-icon" : "justify-start")} onClick={onToggle} aria-label={t("Свернуть меню")}>
            {collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
            {!collapsed && <span>{t("Свернуть")}</span>}
          </button>
        </div>
      )}
    </nav>
  );
}

function GlobalSearch({ open, setOpen }: { open: boolean; setOpen: (v: boolean) => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const [q, setQ] = useState("");
  const [items, setItems] = useState<RegistryRow[]>([]);
  const [hi, setHi] = useState(0);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (open) setTimeout(() => input.current?.focus(), 20);
    else {
      setQ("");
      setItems([]);
    }
  }, [open]);
  useEffect(() => {
    if (!q.trim()) return setItems([]);
    setBusy(true);
    const t = setTimeout(async () => {
      try {
        setItems(await api<RegistryRow[]>("/api/animals/lookup", { query: { q, limit: 8 } }));
        setHi(0);
      } finally {
        setBusy(false);
      }
    }, 160);
    return () => clearTimeout(t);
  }, [q]);
  if (!open) return null;
  const go = (a: RegistryRow) => {
    setOpen(false);
    router.push(`/animals/${a.id}`);
  };
  return (
    <div className="fixed inset-0 z-50 flex justify-center px-4 pt-[12vh]" role="dialog" aria-label={t("Поиск животного")}>
      <div className="anim-fade absolute inset-0 bg-black/45 backdrop-blur-[3px]" onClick={() => setOpen(false)} />
      <div className="popover anim-pop relative h-fit w-full max-w-xl overflow-hidden rounded-[var(--r-2xl)]">
        <div className="flex items-center gap-3 border-b border-line-soft px-4">
          <Search size={16} className="text-ink-3" />
          <input
            ref={input}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
              if (e.key === "ArrowDown") setHi((h) => Math.min(h + 1, items.length - 1));
              if (e.key === "ArrowUp") setHi((h) => Math.max(0, h - 1));
              if (e.key === "Enter" && items[hi]) go(items[hi]);
            }}
            placeholder={t("Найти животное: инв. №, ИНЖ, кличка…")}
            className="h-13 flex-1 bg-transparent text-[15px] outline-none placeholder:text-ink-3"
          />
          <span className="kbd">Esc</span>
        </div>
        <div className="max-h-[50vh] overflow-y-auto p-1.5">
          {!q && <div className="px-3 py-6 text-center text-[13px] text-ink-3">{t("Введите номер или кличку. Учитываются исторические инвентарные номера.")}</div>}
          {q && !busy && items.length === 0 && <div className="px-3 py-6 text-center text-[13px] text-ink-3">{t("Ничего не найдено")}</div>}
          {items.map((a, i) => (
            <button
              key={a.id}
              onMouseEnter={() => setHi(i)}
              onClick={() => go(a)}
              className={cx("flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2.5 text-left", i === hi && "bg-fill")}
            >
              <div className="min-w-0">
                <div className="text-[13.5px]">
                  <span className="tnum font-semibold">№ {a.inventory_number}</span> <span className="text-ink-2">· {a.name || t("без клички")}</span>
                </div>
                <div className="truncate text-[12px] text-ink-3">
                  {a.inzh || a.inzh_raw || t("ИНЖ не указан")} · {a.breed || "—"} · {a.group || "—"} · {a.age || "—"}
                </div>
              </div>
              <StatusPill status={a.status} />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function Popover({ button, children, align = "right" }: { button: (toggle: () => void, open: boolean) => React.ReactNode; children: (close: () => void) => React.ReactNode; align?: "right" | "left" }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const k = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", h);
    document.addEventListener("keydown", k);
    return () => {
      document.removeEventListener("mousedown", h);
      document.removeEventListener("keydown", k);
    };
  }, []);
  return (
    <div className="relative" ref={ref}>
      {button(() => setOpen((o) => !o), open)}
      {open && (
        <div className={cx("popover anim-pop absolute top-11 z-40 min-w-[260px] p-1.5", align === "right" ? "right-0" : "left-0")}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

function Notifications() {
  const { t } = useI18n();
  const { can } = useAuth();
  const r = useApi<{ counts: { active: number; expired_open: number; ending_soon: number } }>("/api/milk-safety");
  const q = useApi<{ by_severity: Record<string, number> }>(can("quality:read") ? "/api/anomalies/summary" : null);
  const items: { href: string; title: string; text: string; tone: string }[] = [];
  if (r.data?.counts.active)
    items.push({ href: "/milk-safety", title: t("{n} {animals} с ограничением на молоко", { n: r.data.counts.active, animals: plural(r.data.counts.active, t("животное"), t("животных"), t("животных")) }), text: t("Молоко не направлять в общий сбор"), tone: "bg-warn" });
  if (r.data?.counts.expired_open) items.push({ href: "/milk-safety", title: t("Истёкшие ограничения не закрыты"), text: t("{expired_open} — требуется решение ветврача", { expired_open: r.data.counts.expired_open }), tone: "bg-info" });
  const crit = q.data?.by_severity?.critical || 0;
  const high = q.data?.by_severity?.high || 0;
  if (crit) items.push({ href: "/quality?severity=critical", title: t("{crit} критичных проблем в данных", { crit }), text: t("Дубли ИНЖ и противоречия статусов"), tone: "bg-crit" });
  if (high) items.push({ href: "/quality?severity=high", title: t("{high} проблем высокой важности", { high }), text: t("Центр контроля данных"), tone: "bg-warn" });
  return (
    <Popover
      button={(toggle) => (
        <button className="btn btn-ghost btn-icon relative" onClick={toggle} aria-label={t("Уведомления")}>
          <Bell size={17} />
          {items.length > 0 && <span className="absolute top-2 right-2 size-2 rounded-full bg-crit ring-2 ring-surface" />}
        </button>
      )}
    >
      {(close) => (
        <div className="w-[320px]">
          <div className="px-2.5 pt-1.5 pb-2 text-[12.5px] font-semibold">{t("Требует внимания")}</div>
          {items.length === 0 && <div className="px-2.5 pb-3 text-[13px] text-ink-3">{t("Новых сигналов нет")}</div>}
          {items.map((i) => (
            <Link key={i.title} href={i.href} onClick={close} className="flex gap-3 rounded-[10px] px-2.5 py-2 hover:bg-fill">
              <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", i.tone)} />
              <span>
                <span className="block text-[13px] font-medium">{i.title}</span>
                <span className="block text-[12px] text-ink-3">{i.text}</span>
              </span>
            </Link>
          ))}
        </div>
      )}
    </Popover>
  );
}

function QuickActions() {
  const { t } = useI18n();
  const { can } = useAuth();
  const router = useRouter();
  const actions = [
    { label: t("Осеменение"), href: "/reproduction?new=1", perm: "reproduction:write" },
    { label: t("Отёл"), href: "/calvings?new=1", perm: "calvings:write" },
    { label: t("Контрольная дойка"), href: "/productivity?new=1", perm: "productivity:write" },
    { label: t("Перевод в группу"), href: "/movements?new=1", perm: "movements:write" },
    { label: t("Ветеринарная запись"), href: "/veterinary?new=1", perm: "veterinary:write" },
    { label: t("Ограничение на молоко"), href: "/milk-safety?new=1", perm: "restrictions:write" },
    { label: t("Выбытие"), href: "/departures?new=1", perm: "departures:write" },
    { label: t("Новое животное"), href: "/animals?new=1", perm: "animals:write" },
  ].filter((a) => can(a.perm));
  if (!actions.length) return null;
  return (
    <Popover
      button={(toggle) => (
        <button className="btn btn-secondary btn-sm hidden sm:inline-flex" onClick={toggle}>
          <Plus size={15} />{" "}{t("Событие")}
        </button>
      )}
    >
      {(close) => (
        <div>
          <div className="px-2.5 pt-1.5 pb-1 text-[12px] text-ink-3">{t("Зарегистрировать")}</div>
          {actions.map((a) => (
            <button
              key={a.href}
              onClick={() => {
                close();
                router.push(a.href);
              }}
              className="block w-full rounded-[10px] px-2.5 py-2 text-left text-[13.5px] hover:bg-fill"
            >
              {a.label}
            </button>
          ))}
        </div>
      )}
    </Popover>
  );
}

function ThemeToggle() {
  const { t } = useI18n();
  const { theme, apply } = useTheme();
  const next = theme === "dark" ? "light" : theme === "light" ? "system" : "dark";
  const label = theme === "dark" ? t("Тёмная тема") : theme === "light" ? t("Светлая тема") : t("Тема как в системе");
  return (
    <button className="btn btn-ghost btn-icon" onClick={() => apply(next)} aria-label={t("{label}. Переключить", { label })} title={t("{label} — нажмите, чтобы переключить", { label })}>
      {theme === "dark" ? <Moon size={17} /> : theme === "light" ? <Sun size={17} /> : <SunMoon size={17} />}
    </button>
  );
}

function UserMenu() {
  const { t, td } = useI18n();
  const { user, logout } = useAuth();
  const router = useRouter();
  const { theme, apply } = useTheme();
  if (!user) return null;
  const initials = user.full_name
    .split(" ")
    .map((x) => x[0])
    .slice(0, 2)
    .join("");
  return (
    <Popover
      button={(toggle) => (
        <button onClick={toggle} className="flex items-center gap-2.5 rounded-full py-1 pr-2.5 pl-1 hover:bg-fill" aria-label={t("Профиль")}>
          <span className="flex size-8 items-center justify-center rounded-full bg-fill-strong text-[12px] font-semibold text-ink">{initials}</span>
          <span className="hidden text-left leading-tight md:block">
            <span className="block text-[13px] font-medium">{user.full_name}</span>
            <span className="block text-[11.5px] text-ink-3">{user.role_labels.map(td).join(", ")}</span>
          </span>
        </button>
      )}
    >
      {(close) => (
        <div className="w-[260px]">
          <div className="px-2.5 py-2">
            <div className="text-[13.5px] font-semibold">{user.full_name}</div>
            <div className="text-[12px] text-ink-3">
              {user.position} · {user.username}
            </div>
            <div className="mt-2 inline-flex rounded-full bg-fill-strong px-2 py-0.5 text-[11.5px] font-medium text-ink-2">{user.role_labels.map(td).join(", ")}</div>
          </div>
          <div className="my-1 h-px bg-line-soft" />
          <div className="flex items-center justify-between px-2.5 py-1.5 text-[13px]">
            <span className="text-ink-2">{t("Язык")}</span>
            <LanguageSwitcher />
          </div>
          <div className="flex items-center justify-between px-2.5 py-1.5 text-[13px]">
            <span className="text-ink-2">{t("Тема")}</span>
            <div className="seg">
              {(["light", "system", "dark"] as const).map((th) => (
                <button key={th} aria-pressed={theme === th} onClick={() => apply(th)} aria-label={THEME_LABELS[th]}>
                  {th === "light" ? <Sun size={13} /> : th === "dark" ? <Moon size={13} /> : t("Авто")}
                </button>
              ))}
            </div>
          </div>
          <Link href="/settings" onClick={close} className="block rounded-[10px] px-2.5 py-2 text-[13.5px] hover:bg-fill">
            {t("Профиль и настройки")}
          </Link>
          <button
            className="block w-full rounded-[10px] px-2.5 py-2 text-left text-[13.5px] text-crit hover:bg-crit-soft"
            onClick={async () => {
              close();
              await logout();
              router.replace("/login");
            }}
          >
            {t("Выйти")}
          </button>
        </div>
      )}
    </Popover>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const { t, locale } = useI18n();
  const { user } = useAuth();
  const path = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [search, setSearch] = useState(false);
  const sys = useApi<{ data_as_of: string; is_demo?: boolean; last_import: { is_demo: boolean } | null }>("/api/settings/system");
  const isDemo = sys.data ? (sys.data.is_demo ?? !!sys.data.last_import?.is_demo) : false;
  const [mac, setMac] = useState(false);
  useEffect(() => setMac(/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)), []);
  useEffect(() => {
    try {
      setCollapsed((localStorage.getItem("lactocore-sidebar") ?? localStorage.getItem("boviid-sidebar")) === "1");
    } catch {
      /* ignore */
    }
    const k = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearch(true);
      }
      if (e.key === "/" && !(e.target as HTMLElement).closest("input,textarea,select")) {
        e.preventDefault();
        setSearch(true);
      }
    };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, []);
  const toggle = () => {
    setCollapsed((c) => {
      try {
        localStorage.setItem("lactocore-sidebar", c ? "0" : "1");
      } catch {
        /* ignore */
      }
      return !c;
    });
  };
  return (
    <div className="min-h-screen">
      <aside className={cx("material fixed inset-y-0 left-0 z-30 hidden border-r border-line-soft transition-[width] duration-200 lg:block", collapsed ? "w-[68px]" : "w-[248px]")}>
        <Sidebar collapsed={collapsed} onToggle={toggle} />
      </aside>
      {drawer && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="anim-fade absolute inset-0 bg-black/45" onClick={() => setDrawer(false)} />
          <aside className="anim-pop absolute inset-y-0 left-0 w-[280px] border-r border-line-soft bg-surface shadow-lg">
            <button className="btn btn-ghost btn-icon absolute top-2.5 right-2" onClick={() => setDrawer(false)} aria-label={t("Закрыть меню")}>
              <X size={17} />
            </button>
            <Sidebar collapsed={false} onNavigate={() => setDrawer(false)} />
          </aside>
        </div>
      )}
      <div className={cx("transition-[padding] duration-200", collapsed ? "lg:pl-[68px]" : "lg:pl-[248px]")}>
        <header className="material sticky top-0 z-20 border-b border-line-soft">
          <div className="flex h-14 items-center gap-2 px-4 sm:px-6 lg:px-8">
            <button className="btn btn-ghost btn-icon lg:hidden" onClick={() => setDrawer(true)} aria-label={t("Меню")}>
              <Menu size={18} />
            </button>
            <button
              onClick={() => setSearch(true)}
              aria-keyshortcuts={mac ? "Meta+K" : "Control+K"}
              className="flex h-9 w-full max-w-[400px] items-center gap-2.5 rounded-xl bg-fill px-3 text-[13.5px] text-ink-3 transition-colors hover:bg-fill-strong"
            >
              <Search size={15} />
              <span className="flex-1 truncate text-left">{t("Поиск животного: инв. №, ИНЖ, кличка")}</span>
              <span className="kbd hidden sm:inline">{mac ? "⌘K" : "Ctrl K"}</span>
            </button>
            <div className="ml-auto flex items-center gap-1.5">
              {user?.demo_session && (
                <span
                  className="pill border border-warn/30 bg-warn-soft font-semibold text-warn"
                  title={t("Сессия открыта через демо-выбор роли (DEMO_MODE). Права роли проверяются сервером; режим предназначен только для презентации.")}
                >
                  {t("Демо-режим")}
                </span>
              )}
              {isDemo && (
                <span
                  className="pill hidden border border-warn/20 bg-warn-soft text-warn md:inline-flex"
                  title={t("Демонстрационный режим: синтетические данные, повторяющие структуру кейса. Данные на {v}. Реальная книга загружается в разделе «Импорт Excel».", { v: sys.data ? new Date(sys.data.data_as_of).toLocaleDateString(locale) : "—" })}
                >
                  {t("Демо-данные")}
                </span>
              )}
              <QuickActions />
              <LanguageSwitcher className="hidden sm:inline-flex" />
              <ThemeToggle />
              <Notifications />
              <UserMenu />
            </div>
          </div>
          {isDemo && (
            <div className="border-t border-line-soft px-4 py-1 text-center text-[11.5px] text-warn md:hidden">{t("Демо-данные · синтетический набор")}</div>
          )}
        </header>
        <InitBanner />
        <main className="mx-auto w-full max-w-[1480px] px-4 py-6 pb-24 sm:px-6 lg:px-8 lg:pt-8 lg:pb-12">{children}</main>
      </div>
      {/* mobile bottom navigation for the most frequent tasks */}
      <nav className="material fixed inset-x-0 bottom-0 z-30 flex h-16 items-stretch border-t border-line-soft pb-[env(safe-area-inset-bottom)] lg:hidden" aria-label={t("Быстрая навигация")}>
        {[
          { href: "/dashboard", label: t("Главная"), icon: LayoutDashboard },
          { href: "/animals", label: t("Реестр"), icon: TableProperties },
          { href: "#search", label: t("Поиск"), icon: Search },
          { href: "/assistant", label: t("Ассистент"), icon: Sparkles },
          { href: "#menu", label: t("Меню"), icon: Menu },
        ].map((i) =>
          i.href.startsWith("#") ? (
            <button key={i.href} onClick={() => (i.href === "#search" ? setSearch(true) : setDrawer(true))} className="flex flex-1 flex-col items-center justify-center gap-1 text-[11px] text-ink-3">
              <i.icon size={19} />
              {i.label}
            </button>
          ) : (
            <Link key={i.href} href={i.href} aria-current={path === i.href ? "page" : undefined} className={cx("flex flex-1 flex-col items-center justify-center gap-1 text-[11px]", path === i.href || path.startsWith(i.href + "/") ? "text-ink" : "text-ink-3")}>
              <i.icon size={19} />
              {i.label}
            </Link>
          ),
        )}
      </nav>
      <GlobalSearch open={search} setOpen={setSearch} />
    </div>
  );
}
