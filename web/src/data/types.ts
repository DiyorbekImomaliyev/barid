// Shapes of the campus data the screens read (a read-only export of the campus store).

export interface Site {
  id: string;
  name: string;
  lat: number;
  lon: number;
  tz: string;
  simulated: boolean;
  provenance: string;
}

export interface Building {
  id: string;
  code: string;
  name: string;
  lat: number;
  lon: number;
  floor_area_m2: number;
  net_area_m2: number;
  use_type: string;
  year_built: number;
}

export interface Floor {
  id: string;
  level: number;
  name: string;
  building: string;
}

export interface Zone {
  id: string;
  area_m2: number;
  setpoint_c: number;
  unoccupied_setpoint_c: number;
  floor: string;
  terminal: string | null;
  terminal_kind: "VAV" | "FCU" | null;
  ahu: string | null;
  ets: string | null;
}

export interface Room {
  id: string;
  name: string;
  use: string;
  area_m2: number;
  capacity: number;
  zone: string;
}

export interface Ahu {
  id: string;
  name: string;
  cooling_capacity_kw: number;
  schedule: string;
  ets: string | null;
}

export interface Follows {
  unit: string;
  schedule: string;
  from: string | null;
  until: string | null;
}

export interface Schedule {
  id: string;
  name: string;
  building: string;
  term_start_min: number[];
  term_end_min: number[];
  break_start_min: number[];
  break_end_min: number[];
  ramadan_start_min: number[];
  ramadan_end_min: number[];
  effective_until?: string;
  effective_from?: string;
}

export interface Ets {
  id: string;
  building: string;
  contracted_tr: number;
}

export interface CalendarEvent {
  id: string;
  kind: string;
  name: string;
  first_day: string;
  last_day: string;
}

export interface Meeting {
  room: string;
  course: string;
  title: string;
  enrolment: number;
  dow: number;
  start: number;
  end: number;
  regime: string;
}

export interface Campus {
  bundle: { id: string; title: string; relate_version: string; licence: string };
  site: Site;
  buildings: Building[];
  floors: Floor[];
  zones: Zone[];
  rooms: Room[];
  ahus: Ahu[];
  follows: Follows[];
  schedules: Schedule[];
  ets: Ets[];
  plant: { id: string; name: string; capacity_tr: number };
  events: CalendarEvent[];
  meetings: Meeting[];
}

export interface Fault {
  id: string;
  rule_id: string;
  code: string;
  title: string;
  severity: number;
  severity_level: "low" | "medium" | "high" | "critical";
  first_seen: string;
  last_seen: string;
  resolved_at: string | null;
  active_minutes: number;
  episodes: number;
  days: number;
  magnitude: number;
  unit: string;
  equipment: string;
  equipment_kind: string;
  zones: string[];
}

export interface Rule {
  id: string;
  code: string;
  title: string;
  /** The rule in a few words ("cooled while empty"); the store's rules carry one. */
  phrase?: string;
  symptom: string;
  causes: string[];
  source: string;
}

export interface QueryRunRef {
  id: string;
  query_id: string;
  row_count: number;
  params_json: string;
  at: string;
}

export interface Judgment {
  id: string;
  claim: string;
  question: string;
  confidence: number;
  severity: number;
  severity_level: string;
  status: string;
  session: string;
  model: string;
  as_of: string;
  created_at: string;
  estimate_id?: string;
  estimated_kwh?: number;
  estimated_kwh_low?: number;
  estimated_kwh_high?: number;
  saving_status?: string;
  saving_note?: string;
  about: { kind: string; id: string }[];
  runs: QueryRunRef[];
  recommends: string[];
}

export interface Outcome {
  id: string;
  verdict: "verified" | "inconclusive" | "not_verified";
  verdict_reason: string;
  saved_kwh: number;
  ci_low: number;
  ci_high: number;
  confidence: number;
  saved_kwh_elec: number;
  saved_qar: number;
  saved_tco2: number;
  saved_pct: number;
  baseline_kwh: number;
  actual_kwh: number;
  baseline_start: string;
  baseline_end: string;
  reporting_start: string;
  reporting_end: string;
  baseline_meets_g14: boolean;
  meets_g14_fsu: boolean;
  cv_rmse: number;
  nmbe: number;
  r2: number;
  fsu: number;
  method: string;
  selected_baseline: string;
  impact_assumptions: string;
  plant_kw_per_tr: number;
  tariff_qar_per_kwh: number;
  grid_kgco2_per_kwh: number;
  meter: string;
  unit: string;
}

export interface Intervention {
  id: string;
  title?: string;
  action: string;
  status: string;
  kind?: string;
  building?: string;
  start?: string;
  param_change?: string;
  param_replaces?: string;
  param_schedule?: string;
  targets: { kind: string; id: string }[];
  outcome: Outcome | null;
}

export interface QueryDef {
  id: string;
  title: string;
  description: string;
  cypher: string;
  params: Record<string, string>;
}

export interface QueryRun {
  id: string;
  query: string;
  params: Record<string, unknown>;
  recorded_rows: number;
  rerun_rows: number;
  rerun_ms: number;
  columns: string[];
  rows: Record<string, unknown>[];
  rows_hash: string;
  at: string;
  error: string | null;
}

export interface Evidence {
  queries: Record<string, QueryDef>;
  runs: Record<string, QueryRun>;
}

export interface Series {
  start: string;
  hours: number;
  step: string;
  streams: Record<string, (number | null)[]>;
}

export interface DayRow {
  meter: string;
  day: string;
  kwh: number;
  peak: number;
  day_type: string;
  regime: string;
  idle: boolean;
}

/** The clock of the screens that read the store, and what built the bundle they read. */
export interface Meta {
  /** The instant those screens stand on: 23:00 on the store's last day of data. */
  as_of: string;
  /** The store file the bundle was exported from. */
  store: string;
  /** The versions that built the bundle, and the digest of its graph. */
  build: { barid: string; schema: string; relate: string; digest: string };
}

/** The sample fixtures' clock: their as-of time, when they were made and the stores they were made from. */
export interface SampleMeta {
  as_of: string;
  exported_at: string;
  stores: string[];
}

/** One day of the site: the calendar's kind of day and the cooling each metered building, unit or plant drew. */
export interface EnergyDay {
  day: string;
  /** "term", "break", "ramadan", "saturday" or "closed" (Fridays and holidays). */
  day_type: string;
  /** kWh of chilled water, by the id of what the meter meters. */
  kwh: Record<string, number>;
}

/** The last year of days to the store's last day of data, by day, oldest first. */
export type DailyEnergy = ReadonlyMap<string, EnergyDay>;

/** A note a person left on a finding. */
export interface Note {
  role: string;
  at: string;
  text: string;
}

/** A finding a person dismissed for now, with the reason and until when. */
export interface Dismissal {
  by: string;
  at: string;
  reason: string;
  note: string;
  until: string;
}

export interface Annotations {
  /** Notes by finding id. Notes from two roles both show; the finding stays open until one of them decides. */
  notes: Record<string, Note[]>;
  dismissed: Dismissal;
}

/** reports/mv/campus_<id>_daily.csv and the headline fields of campus_<id>.json. */
export interface MvReport {
  intervention: string;
  saved_kwh: number;
  saved_pct: number;
  baseline_kwh: number;
  actual_kwh: number;
  ci_low: number;
  ci_high: number;
  confidence: number;
  fsu: number;
  fsu_68: number;
  meets_g14_fsu: boolean;
  cv_rmse: number;
  nmbe: number;
  r2: number;
  selected_baseline: string;
  baseline_window: [string, string];
  reporting_window: [string, string];
  true_saved_kwh: number;
  true_in_interval: boolean;
}

export type MvDaily = Record<"I1" | "I2", { days: { day: string; baseline: number; actual: number }[]; report: MvReport }>;
