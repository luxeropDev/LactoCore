import {
  ArrowLeftRight,
  BarChart3,
  Brain,
  ListChecks,
  Baby,
  BookOpenCheck,
  FileSpreadsheet,
  FileText,
  HeartPulse,
  LayoutDashboard,
  LogOut,
  type LucideIcon,
  Milk,
  ScanLine,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Syringe,
  TableProperties,
  Dna,
} from "lucide-react";
import { msg } from "@/i18n";

export type NavItem = { href: string; label: string; icon: LucideIcon; perm?: string };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    label: msg("Обзор"),
    items: [
      { href: "/dashboard", label: msg("Главная"), icon: LayoutDashboard, perm: "dashboard:read" },
      { href: "/tasks", label: msg("Задачи на сегодня"), icon: ListChecks, perm: "tasks:read" },
      { href: "/animals", label: msg("Реестр животных"), icon: TableProperties, perm: "animals:read" },
      { href: "/passports", label: msg("Цифровые паспорта"), icon: ScanLine, perm: "animals:read" },
    ],
  },
  {
    label: msg("Учёт"),
    items: [
      { href: "/reproduction", label: msg("Воспроизводство"), icon: Dna, perm: "reproduction:read" },
      { href: "/calvings", label: msg("Отёлы"), icon: Baby, perm: "calvings:read" },
      { href: "/productivity", label: msg("Продуктивность"), icon: Milk, perm: "productivity:read" },
      { href: "/movements", label: msg("Перемещения"), icon: ArrowLeftRight, perm: "movements:read" },
      { href: "/departures", label: msg("Выбытие"), icon: LogOut, perm: "departures:read" },
    ],
  },
  {
    label: msg("Ветеринария"),
    items: [
      { href: "/veterinary", label: msg("Ветжурнал"), icon: HeartPulse, perm: "veterinary:read" },
      { href: "/vet-events", label: msg("Ветмероприятия"), icon: Syringe, perm: "vet_events:read" },
      { href: "/milk-safety", label: msg("Безопасность молока"), icon: ShieldAlert, perm: "restrictions:read" },
    ],
  },
  {
    label: msg("Аналитика"),
    items: [
      { href: "/analytics", label: msg("Аналитика стада"), icon: BarChart3, perm: "analytics:read" },
      { href: "/ml", label: msg("ML-платформа"), icon: Brain, perm: "ml:read" },
      { href: "/quality", label: msg("Контроль данных"), icon: ShieldCheck, perm: "quality:read" },
      { href: "/assistant", label: msg("AI-ассистент"), icon: Sparkles, perm: "ai:query" },
    ],
  },
  {
    label: msg("Система"),
    items: [
      { href: "/import", label: msg("Импорт Excel"), icon: FileSpreadsheet, perm: "import:run" },
      { href: "/reports", label: msg("Отчёты"), icon: FileText, perm: "reports:read" },
      { href: "/audit", label: msg("Журнал аудита"), icon: BookOpenCheck, perm: "audit:read" },
      { href: "/settings", label: msg("Настройки"), icon: Settings },
    ],
  },
];
