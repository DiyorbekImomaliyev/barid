import { readFileSync } from "node:fs";

/** What the campus bundle on disk says about its findings, read independently of the page that must agree with it. */
const dir = new URL("../public/data/qa-doh-campus/", import.meta.url);
const lines = (name: string): Record<string, unknown>[] =>
  readFileSync(new URL(name, dir), "utf8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as Record<string, unknown>);

const HOUR = 3_600_000;
export const DAY = 24 * HOUR;
const instant = (text: string) => new Date(text.replace(/\[.*\]$/, "")).getTime();

export interface StoreFault {
  id: string;
  rule: string;
  kind: "Zone" | "AHU" | "ETS";
  equipment: string;
  /** The building's id ("QA-DOH-LIB"). */
  building: string;
  zones: string[];
  open: boolean;
  from: number;
  /** The instant it ended (the hour after the last it was seen); null while it runs. */
  to: number | null;
  /** What the selection link names: the card when the finding has one, else the finding. */
  card: string;
}

export interface Store {
  faults: StoreFault[];
  buildings: Map<string, string>;
  /** The latest hour the data covers, an instant. */
  latest: number;
  /** The first hour the time can stand on. */
  earliest: number;
  /** Days of hourly readings the bundle keeps. */
  hourlyDays: number;
}

let cached: Store | null = null;

export function store(): Store {
  if (cached) return cached;
  const nodes = lines("nodes.jsonl") as { id: string; labels: string[]; props: Record<string, string | number> }[];
  const rels = lines("rels.jsonl") as { s: string; t: string; type: string }[];
  const buildings = new Map(nodes.filter((n) => n.labels.includes("Building")).map((n) => [String(n.props.code), String(n.props.name)]));
  const cards = new Set(nodes.filter((n) => n.labels.includes("InboxItem")).map((n) => n.id));
  const on = new Map(rels.filter((r) => r.type === "ON").map((r) => [r.s, r.t]));
  const symptoms = new Map<string, string[]>();
  for (const r of rels.filter((x) => x.type === "SYMPTOM_IN")) symptoms.set(r.s, [...(symptoms.get(r.s) ?? []), r.t]);
  const faults = nodes
    .filter((n) => n.labels.includes("Fault"))
    .map((n): StoreFault => {
      const equipment = on.get(n.id) ?? "";
      const kind = /-L\d+-Z\d+$/.test(equipment) ? "Zone" : equipment.startsWith("ETS-") ? "ETS" : "AHU";
      const code = equipment.startsWith("ETS-") ? equipment.slice(4) : (equipment.split("-")[0] ?? "");
      const props = n.props;
      const open = props.status === "open";
      return {
        id: n.id,
        rule: String(props.rule_id),
        kind,
        equipment,
        building: `QA-DOH-${code}`,
        zones: kind === "Zone" ? [equipment, ...(symptoms.get(n.id) ?? [])] : (symptoms.get(n.id) ?? []),
        open,
        from: instant(String(props.first_seen)),
        to: open ? null : instant(String(props.last_seen)) + HOUR,
        card: cards.has(`C-${n.id}`) ? `C-${n.id}` : n.id,
      };
    });
  const series = JSON.parse(readFileSync(new URL("series.json", dir), "utf8")) as { calendar: [string, string][] };
  const hourly = JSON.parse(readFileSync(new URL("hourly.json", dir), "utf8")) as { hours: number };
  const last = series.calendar.at(-1)?.[0] ?? "";
  const first = series.calendar[0]?.[0] ?? "";
  cached = {
    faults,
    buildings,
    latest: Date.parse(`${last}T23:00:00+03:00`),
    earliest: Date.parse(`${first}T01:00:00+03:00`),
    hourlyDays: Math.round(hourly.hours / 24),
  };
  return cached;
}

/** Findings running at `t`: seen by then and not yet ended. */
export const runningAt = (faults: readonly StoreFault[], t: number) => faults.filter((f) => f.from <= t && (f.to === null || f.to > t));
