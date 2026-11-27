import { cx, SEVERITY_LABEL, STATUS_LABEL } from "@/lib/format";

type Tone = "neutral" | "accent" | "ok" | "warn" | "crit" | "info";
const TONES: Record<Tone, string> = {
  neutral: "bg-sunken text-ink-2",
  accent: "bg-accent-soft text-accent-soft-ink",
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  crit: "bg-crit-soft text-crit",
  info: "bg-info-soft text-info",
};

export function Pill({ tone = "neutral", dot, children, className, title }: { tone?: Tone; dot?: boolean; children: React.ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cx("pill", dot && "pill-dot", TONES[tone], className)}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, Tone> = { active: "ok", sold: "info", culled: "warn", dead: "crit", departed: "neutral" };
export function StatusPill({ status, label }: { status: string; label?: string }) {
  return (
    <Pill tone={STATUS_TONE[status] || "neutral"} dot>
      {label || STATUS_LABEL[status] || status}
    </Pill>
  );
}

const SEV_TONE: Record<string, Tone> = { critical: "crit", high: "warn", medium: "info", low: "neutral" };
export function SeverityPill({ severity, compact }: { severity: string; compact?: boolean }) {
  return (
    <Pill tone={SEV_TONE[severity] || "neutral"} dot>
      {compact ? SEVERITY_LABEL[severity]?.slice(0, 4) : SEVERITY_LABEL[severity] || severity}
    </Pill>
  );
}

export function SeverityDot({ severity }: { severity: string | null }) {
  if (!severity) return null;
  const color = { critical: "bg-crit", high: "bg-warn", medium: "bg-info", low: "bg-ink-3" }[severity] || "bg-ink-3";
  return <span className={cx("inline-block size-2 rounded-full", color)} />;
}

const INZH_TONE: Record<string, [Tone, string]> = {
  valid: ["ok", "Корректный"],
  repaired: ["info", "Восстановлен"],
  malformed: ["warn", "Некорректный"],
  missing: ["neutral", "Не указан"],
  duplicate: ["crit", "Дубликат"],
};
export function InzhBadge({ status }: { status: string }) {
  if (status === "valid") return null;
  const [tone, label] = INZH_TONE[status] || ["neutral", status];
  return (
    <Pill tone={tone} title="Статус проверки ИНЖ">
      {label}
    </Pill>
  );
}

export function ResolutionPill({ status, note }: { status: string; note?: string | null }) {
  if (status === "resolved" || status === "manual") return null;
  const map: Record<string, [Tone, string]> = {
    resolved_low: ["info", "Низкая уверенность"],
    ambiguous: ["warn", "Неоднозначно"],
    unresolved: ["crit", "Не сопоставлено"],
  };
  const [tone, label] = map[status] || ["neutral", status];
  return (
    <Pill tone={tone} title={note || undefined}>
      {label}
    </Pill>
  );
}
