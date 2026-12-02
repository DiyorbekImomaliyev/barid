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

export interface Series {
  start: string;
  hours: number;
  step: string;
  streams: Record<string, (number | null)[]>;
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
