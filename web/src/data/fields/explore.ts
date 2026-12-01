import type { FieldQueries } from "@/data/source-wasm";
import type { Campus, Fault, Meta, Rule } from "@/data/types";
import type { Manifest, Row, RunResult } from "@/relate/types";

/**
 * The fields Explore draws from the store: its clock, the campus, its faults and the detection rules, each from one
 * catalogue query (`queries/catalog/web_explore_*.cypher`, `agent_store_horizon`) and shaped here into the Dataset
 * field. The stores and the fixtures carry the same properties; a stored node's `primary_label` is the store's own
 * bookkeeping and is dropped. Its readings come from the bundle's files (`fields/bundle.ts`).
 */

type Props = Record<string, unknown>;

function propsOf(value: unknown): Props {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error("a row's properties are not a map");
  return Object.fromEntries(Object.entries(value).filter(([key]) => key !== "primary_label"));
}

/** The lists of the campus, by the `part` the query gives each row. */
const LISTS = {
  building: "buildings",
  floor: "floors",
  zone: "zones",
  room: "rooms",
  ahu: "ahus",
  follows: "follows",
  schedule: "schedules",
  ets: "ets",
  event: "events",
  meeting: "meetings",
} as const satisfies Record<string, keyof Campus>;

type ListPart = keyof typeof LISTS;
const ONE = ["bundle", "site", "plant"] as const;
type OnePart = (typeof ONE)[number];

const isListPart = (part: string): part is ListPart => Object.hasOwn(LISTS, part);
const isOnePart = (part: string): part is OnePart => (ONE as readonly string[]).includes(part);

/** `web_explore_campus`: one row per part, each its properties and the ids it points at, grouped into the campus. */
export function campusOf({ rows }: Pick<RunResult, "rows">): Campus {
  const lists: Record<ListPart, Props[]> = {
    building: [],
    floor: [],
    zone: [],
    room: [],
    ahu: [],
    follows: [],
    schedule: [],
    ets: [],
    event: [],
    meeting: [],
  };
  const one: Partial<Record<OnePart, Props>> = {};
  for (const row of rows) {
    const part = typeof row.part === "string" ? row.part : "";
    const item = { ...propsOf(row.props), ...propsOf(row.links) };
    if (isListPart(part)) lists[part].push(item);
    else if (isOnePart(part)) one[part] = item;
    else throw new Error(`a campus row names an unknown part "${part}"`);
  }
  const { bundle, site, plant } = one;
  if (!bundle || !site || !plant) throw new Error("the campus has no bundle, site or plant");
  if (lists.building.length === 0) throw new Error("the campus has no buildings");
  const campus = { bundle, site, plant } as Props;
  for (const [part, key] of Object.entries(LISTS)) campus[key] = lists[part as ListPart];
  return campus as unknown as Campus;
}

const HOUR_MS = 3_600_000;

/**
 * When a fault ended. The store marks a finished fault `status: "resolved"` and keeps the last hour it was seen; it ended
 * when that hour did. A running fault has no end. A fault that already carries `resolved_at` (the fixtures) keeps it.
 */
export function endOf(props: Props): string | null {
  if (typeof props.resolved_at === "string") return props.resolved_at;
  if (props.status !== "resolved") return null;
  const last = typeof props.last_seen === "string" ? new Date(props.last_seen.replace(/\[.*\]$/, "")).getTime() : Number.NaN;
  if (Number.isNaN(last)) throw new Error(`the resolved fault ${String(props.id)} has no last hour seen`);
  return new Date(last + HOUR_MS).toISOString();
}

/** `web_explore_faults`: each fault's properties, when it ended, the unit or zone it is on, and the zones its symptoms show in. */
export function faultsOf({ rows }: Pick<RunResult, "rows">): Fault[] {
  return rows.map((row: Row) => {
    if (!Array.isArray(row.zones)) throw new Error("a fault's zones are not a list");
    const props = propsOf(row.props);
    return { ...props, resolved_at: endOf(props), equipment: row.equipment, equipment_kind: row.equipment_kind, zones: row.zones } as unknown as Fault;
  });
}

/** `web_explore_rules`: each rule's properties. */
export function rulesOf({ rows }: Pick<RunResult, "rows">): Rule[] {
  return rows.map((row: Row) => propsOf(row.props) as unknown as Rule);
}

/**
 * `agent_store_horizon` with the bundle's manifest: the store's last day of data is the day Explore stands on, at its
 * last hour (the site is on Doha time, +03:00 all year); the manifest names the store and what built the bundle.
 */
export function metaOf({ rows }: Pick<RunResult, "rows">, manifest: unknown): Meta {
  const last = rows[0]?.last_day;
  if (typeof last !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(last)) throw new Error("the store has no last day of data");
  const m = propsOf(manifest) as Partial<Manifest>;
  const store = m.provenance?.store;
  if (!store || !m.versions || !m.digest) throw new Error("the manifest names no store, versions or digest");
  const { barid, schema, relate } = m.versions;
  return { as_of: `${last}T23:00:00+03:00`, store, build: { barid, schema, relate, digest: m.digest } };
}

/** The Relate source's readers for Explore's fields. */
export const EXPLORE_READ = {
  meta: { query: "agent_store_horizon", params: {}, with: "manifest.json", shape: metaOf },
  campus: { query: "web_explore_campus", params: {}, shape: campusOf },
  faults: { query: "web_explore_faults", params: {}, shape: faultsOf },
  rules: { query: "web_explore_rules", params: {}, shape: rulesOf },
} as const satisfies FieldQueries;
