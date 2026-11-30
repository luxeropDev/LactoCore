import { cx, SEVERITY_LABEL, STATUS_LABEL } from "@/lib/format";
import { useI18n, msg } from "@/i18n";

type Tone = "neutral" | "accent" | "ok" | "warn" | "crit" | "info";
const TONES: Record<Tone, string> = {
  neutral: "bg-fill text-ink-2",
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
  const { td } = useI18n(); // subscribe: STATUS_LABEL is translated on read
  return (
    <Pill tone={STATUS_TONE[status] || "neutral"} dot>
      {STATUS_LABEL[status] || td(label) || status}
    </Pill>
  );
}

const SEV_TONE: Record<string, Tone> = { critical: "crit", high: "warn", medium: "info", low: "neutral" };
export function SeverityPill({ severity, compact }: { severity: string; compact?: boolean }) {
  useI18n(); // subscribe: SEVERITY_LABEL is translated on read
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
  valid: ["ok", msg("Корректный")],
  repaired: ["info", msg("Восстановлен")],
  malformed: ["warn", msg("Некорректный")],
  missing: ["neutral", msg("Не указан")],
  duplicate: ["crit", msg("Дубликат")],
};
export function InzhBadge({ status }: { status: string }) {
  const { t } = useI18n();
  if (status === "valid") return null;
  const [tone, label] = INZH_TONE[status] || ["neutral", status];
  return (
    <Pill tone={tone} title={t("Статус проверки ИНЖ")}>
      {t(label)}
    </Pill>
  );
}

export function ResolutionPill({ status, note }: { status: string; note?: string | null }) {
  const { t } = useI18n();
  if (status === "resolved" || status === "manual") return null;
  const map: Record<string, [Tone, string]> = {
    resolved_low: ["info", t("Низкая уверенность")],
    ambiguous: ["warn", t("Неоднозначно")],
    unresolved: ["crit", t("Не сопоставлено")],
  };
  const [tone, label] = map[status] || ["neutral", status];
  return (
    <Pill tone={tone} title={note || undefined}>
      {label}
    </Pill>
  );
}
