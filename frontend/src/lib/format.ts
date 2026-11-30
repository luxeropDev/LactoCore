import { intlLocale, msgMap, t } from "@/i18n";

/* Locale-aware formatting: dates, numbers and month names follow the UI language (ru-RU / kk-KZ).
 * Stored values are never changed — only their presentation. */
export function fmtDate(s?: string | null, opts?: { short?: boolean }) {
  if (!s) return "—";
  const d = new Date(s.length === 10 ? s + "T00:00:00" : s);
  if (Number.isNaN(d.getTime())) return s;
  return d.toLocaleDateString(intlLocale(), opts?.short ? { day: "2-digit", month: "2-digit", year: "2-digit" } : { day: "2-digit", month: "2-digit", year: "numeric" });
}

export function fmtDateTime(s?: string | null) {
  if (!s) return "—";
  const d = new Date(s);
  return d.toLocaleString(intlLocale(), { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function fmtMonth(s?: string | null) {
  if (!s) return "";
  const [y, m] = s.split("-");
  const names = [t("янв"), t("фев"), t("мар"), t("апр"), t("май"), t("июн"), t("июл"), t("авг"), t("сен"), t("окт"), t("ноя"), t("дек")];
  return `${names[Number(m) - 1]} ${y.slice(2)}`;
}

export function fmtNum(n?: number | null, digits = 0) {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return n.toLocaleString(intlLocale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return few;
  return many;
}

export function todayISO() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export const SEVERITY_LABEL: Record<string, string> = msgMap({ critical: "Критично", high: "Высокая", medium: "Средняя", low: "Низкая" });
export const STATUS_LABEL: Record<string, string> = msgMap({ active: "В стаде", departed: "Выбыла", sold: "Продана", culled: "Выбракована", dead: "Погибла" });
export const ANOMALY_STATUS_LABEL: Record<string, string> = msgMap({
  open: "Открыто",
  reviewed: "Проверено",
  resolved: "Решено",
  dismissed: "Отклонено",
  obsolete: "Не воспроизводится",
});

export function cx(...a: (string | false | null | undefined)[]) {
  return a.filter(Boolean).join(" ");
}
