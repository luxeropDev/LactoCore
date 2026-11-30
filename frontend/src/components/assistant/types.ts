import { msg } from "@/i18n";
export type Basis = "fact" | "calc" | "rule" | "ml" | "none";
export type Column = { key: string; label: string; type?: string | null };

export type MetricItem = {
  label: string;
  value: number | null;
  display: string;
  unit?: string;
  basis?: Basis;
  prev?: number;
  delta_display?: string;
  delta_pct?: number | null;
  trend?: "good" | "bad";
  hint?: string;
};

export type ModelMeta = {
  name: string;
  title: string;
  state: "deployed" | "failed_gate" | "not_deployed" | "not_trained" | "training" | "failed";
  purpose?: string | null;
  version: number | null;
  algorithm?: string | null;
  data_origin?: string | null;
  trained_at?: string | null;
  deployed_at?: string | null;
  gate_passed?: boolean | null;
  failed_checks?: string[];
  predictions_as_of?: string | null;
  predictions?: number;
  stale?: boolean;
  limitations?: string[];
  metrics?: Record<string, number> | null;
};

export type EvidenceItem = { claim: string; value: string; basis: Basis; period?: string; n?: number; source?: string; comparison?: string };

export type Block =
  | { type: "metrics"; items: MetricItem[] }
  | { type: "table"; title: string; columns: Column[]; rows: Record<string, unknown>[]; total: number; truncated: boolean; basis?: Basis; animal_links?: boolean }
  | { type: "chart"; kind: "bar" | "line"; title?: string; x: string; x_type?: string; series: { key: string; label: string }[]; data: Record<string, unknown>[] }
  | { type: "ml"; models: ModelMeta[] }
  | { type: "evidence"; items: EvidenceItem[] }
  | { type: "recommendations"; items: { text: string; because?: string; query?: string; href?: string }[] }
  | { type: "clarification"; question: string; options: { label: string; skill?: string; query: string; score?: number }[] };

export type Answer = {
  status: string;
  conversation_id: string;
  message_id?: number;
  text: string;
  blocks: Block[];
  suggestions: string[];
  basis: Basis;
  methodology?: string | null;
  period?: string | null;
  links?: { label: string; href: string }[];
  nlu: {
    skill?: string;
    skill_title?: string;
    confidence?: number;
    decision?: string;
    alternatives?: { skill: string; score: number }[];
    entities?: Record<string, unknown>;
    concepts?: string[];
    legacy_rule?: string | null;
  };
  context: { used: boolean; notes: string[] };
  plan: Record<string, unknown>[];
  sql?: string[];
  sources: { tables: string[]; data_as_of: string; reference_date: string; data_origin: string };
  models?: ModelMeta[] | null;
  mode: { configured: string; used: string; provider_model: string | null; notes: string[] };
  engine: string;
  duration_ms: number;
  /** present for non-Russian UI: whether every generated sentence had a translation template */
  language?: { requested: string; complete: boolean; untranslated_phrases: number };
};

export type Msg = { id: string; role: "user" | "assistant"; text: string; answer?: Answer; error?: string; pending?: boolean };

export type Status = {
  mode: { active: "local" | "hybrid" | "external"; provider_model: string | null; share: Record<string, boolean> | null; source: string };
  local: { nlu: { type: string; phrases: number; skills: number; train_ms: number | null; trained: boolean }; description: string };
  suggestions: string[];
  skills: { name: string; title: string }[];
  models: ModelMeta[] | null;
  data: { as_of: string; reference_date: string; origin: string; demo: boolean };
  limits: { context_ttl_minutes: number; max_messages: number };
};

export type ConversationRow = { id: string; title: string; messages: number; updated_at: string | null };
export type ConversationView = {
  id: string;
  title: string;
  context: { active: boolean; skill: string | null; subject: string | null; animal: string | null; period: string | null; group: string | null };
  messages: { id: number; role: "user" | "assistant"; content: string; payload: Answer | null; at: string | null }[];
};

export const BASIS_LABEL: Record<Basis, { label: string; tone: "neutral" | "info" | "accent" | "warn" }> = {
  fact: { label: msg("Факт учёта"), tone: "neutral" },
  calc: { label: msg("Расчёт по данным"), tone: "info" },
  rule: { label: msg("Правило (не ML)"), tone: "warn" },
  ml: { label: msg("ML-модель"), tone: "accent" },
  none: { label: "—", tone: "neutral" },
};
