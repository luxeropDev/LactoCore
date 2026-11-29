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

export type NavItem = { href: string; label: string; icon: LucideIcon; perm?: string };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    label: "Обзор",
    items: [
      { href: "/dashboard", label: "Главная", icon: LayoutDashboard, perm: "dashboard:read" },
      { href: "/tasks", label: "Задачи на сегодня", icon: ListChecks, perm: "tasks:read" },
      { href: "/animals", label: "Реестр животных", icon: TableProperties, perm: "animals:read" },
      { href: "/passports", label: "Цифровые паспорта", icon: ScanLine, perm: "animals:read" },
    ],
  },
  {
    label: "Учёт",
    items: [
      { href: "/reproduction", label: "Воспроизводство", icon: Dna, perm: "reproduction:read" },
      { href: "/calvings", label: "Отёлы", icon: Baby, perm: "calvings:read" },
      { href: "/productivity", label: "Продуктивность", icon: Milk, perm: "productivity:read" },
      { href: "/movements", label: "Перемещения", icon: ArrowLeftRight, perm: "movements:read" },
      { href: "/departures", label: "Выбытие", icon: LogOut, perm: "departures:read" },
    ],
  },
  {
    label: "Ветеринария",
    items: [
      { href: "/veterinary", label: "Ветжурнал", icon: HeartPulse, perm: "veterinary:read" },
      { href: "/vet-events", label: "Ветмероприятия", icon: Syringe, perm: "vet_events:read" },
      { href: "/milk-safety", label: "Безопасность молока", icon: ShieldAlert, perm: "restrictions:read" },
    ],
  },
  {
    label: "Аналитика",
    items: [
      { href: "/analytics", label: "Аналитика стада", icon: BarChart3, perm: "analytics:read" },
      { href: "/ml", label: "ML-платформа", icon: Brain, perm: "ml:read" },
      { href: "/quality", label: "Контроль данных", icon: ShieldCheck, perm: "quality:read" },
      { href: "/assistant", label: "AI-ассистент", icon: Sparkles, perm: "ai:query" },
    ],
  },
  {
    label: "Система",
    items: [
      { href: "/import", label: "Импорт Excel", icon: FileSpreadsheet, perm: "import:run" },
      { href: "/reports", label: "Отчёты", icon: FileText, perm: "reports:read" },
      { href: "/audit", label: "Журнал аудита", icon: BookOpenCheck, perm: "audit:read" },
      { href: "/settings", label: "Настройки", icon: Settings },
    ],
  },
];
