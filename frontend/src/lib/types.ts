export type User = {
  id: number;
  username: string;
  full_name: string;
  position: string | null;
  roles: string[];
  role_labels: string[];
  permissions: string[];
  /** true when the session was opened through the demo role selector (DEMO_MODE) */
  demo_session?: boolean;
};

export type Page<T> = { items: T[]; total: number; page: number; page_size: number };

export type AnimalBrief = {
  id: number;
  name: string | null;
  inzh: string | null;
  inzh_raw: string | null;
  inzh_status: string;
  inventory_number: string | null;
  sex: "F" | "M" | null;
  breed: string | null;
  birth_date: string | null;
  age: string | null;
  group: string | null;
  group_id: number | null;
  status: string;
  status_label: string;
};

export type RegistryRow = AnimalBrief & {
  alerts: number;
  alert_severity: Severity | null;
  restricted: boolean;
  needs_review: boolean;
  origin_type: string | null;
};

export type Severity = "critical" | "high" | "medium" | "low";

export type Identifier = { type: string; value: string; raw: string | null; valid_from: string | null; valid_to: string | null; is_current: boolean };

export type Restriction = {
  id: number;
  animal_id: number;
  vet_record_id: number | null;
  medication: string;
  start_date: string;
  end_date: string | null;
  basis: string;
  status: string;
  effective_status: string;
  days_left: number | null;
  created_by: string | null;
  created_at: string | null;
  closed_by: string | null;
  closed_at: string | null;
  close_note: string | null;
  history: { at: string; by: string; action: string; note?: string; end_date?: string }[];
  animal?: AnimalBrief;
};

export type Resolution = { status: string; label: string; confidence: number | null; note: string | null; inventory_raw: string | null };
export type Source = { sheet: string | null; row: number | null };

export type Insemination = {
  id: number;
  animal_id: number | null;
  date: string | null;
  bull: string | null;
  bull_id: number | null;
  semen_type: string | null;
  technician: string | null;
  heat_detection: string | null;
  attempt_number: number | null;
  notes: string | null;
  ultrasound_date: string | null;
  ultrasound_result: string | null;
  ultrasound_label: string | null;
  source: Source;
  resolution: Resolution;
  animal?: AnimalBrief | null;
};

export type Calf = { id: number; sex: "F" | "M" | null; sex_raw: string | null; weight_kg: number | null; inventory_number: string | null; is_alive: boolean | null; calf_animal_id: number | null };
export type Calving = {
  id: number;
  animal_id: number | null;
  date: string | null;
  lactation_number: number | null;
  course: string | null;
  course_label: string | null;
  complications: string | null;
  has_complications: boolean;
  calf_count: number;
  notes: string | null;
  calves: Calf[];
  source: Source;
  resolution: Resolution;
  animal?: AnimalBrief | null;
};

export type Milk = {
  id: number;
  under_restriction?: boolean;
  animal_id: number | null;
  date: string | null;
  milk_kg: number | null;
  fat_pct: number | null;
  protein_pct: number | null;
  scc_thousand: number | null;
  lactation_number: number | null;
  lactation_number_raw: number | null;
  days_in_milk: number | null;
  is_valid: boolean;
  source: Source;
  resolution: Resolution;
  animal?: AnimalBrief | null;
};

export type VetRecord = {
  id: number;
  animal_id: number | null;
  date: string | null;
  diagnosis: string | null;
  category: string | null;
  category_label: string | null;
  treatment?: string | null;
  medication?: string | null;
  dose?: string | null;
  duration_days?: number | null;
  end_date?: string | null;
  veterinarian?: string | null;
  outcome?: string | null;
  notes?: string | null;
  source: Source;
  resolution: Resolution;
  animal?: AnimalBrief | null;
};

export type VetEvent = {
  id: number;
  date: string | null;
  type: string;
  type_label: string;
  title: string;
  product: string | null;
  scope: string;
  animal_id: number | null;
  group_id: number | null;
  group: string | null;
  responsible: string | null;
  animals_count: number | null;
  notes: string | null;
  animal?: AnimalBrief | null;
};

export type Movement = {
  id: number;
  animal_id: number | null;
  date: string | null;
  from_group: string | null;
  to_group: string | null;
  responsible: string | null;
  reason: string | null;
  source: Source;
  resolution: Resolution;
  animal?: AnimalBrief | null;
};

export type Departure = {
  id: number;
  animal_id: number | null;
  date: string | null;
  type: string | null;
  type_label: string | null;
  reason: string | null;
  destination: string | null;
  weight_kg: number | null;
  source: Source;
  resolution: Resolution;
  animal?: AnimalBrief | null;
};

export type Anomaly = {
  id: number;
  code: string;
  category: string;
  category_label: string;
  severity: Severity;
  title: string;
  description: string;
  suggested_action: string | null;
  animal: AnimalBrief | null;
  entity_type: string | null;
  entity_id: number | null;
  source_sheet: string | null;
  source_row: number | null;
  details: Record<string, unknown> | null;
  status: string;
  resolution_note: string | null;
  assigned_to_id: number | null;
  assigned_to: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  detected_at: string | null;
};

export type Dictionaries = {
  groups: { id: number; code: string; name: string; category: string }[];
  breeds: { id: number; code: string; name: string }[];
  bulls: { id: number; code: string | null; name: string; country: string | null }[];
  statuses: { code: string; label: string }[];
};

export type TimelineEvent = {
  date: string | null;
  type: string;
  category: string;
  title: string;
  description: string | null;
  meta: Record<string, unknown>;
  source: Source | null;
};
