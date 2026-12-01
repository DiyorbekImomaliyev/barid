import type { FieldReader } from "@/data/fields/compose";
import { FIELDS, type FieldRegistry } from "@/data/fields/registry";
import { DataError, LOAD_TIMEOUT_MS, unreachableText, type Dataset, type DatasetField } from "@/data/source";
import type { DailyEnergy, EnergyDay, Series } from "@/data/types";

/**
 * The bundle's files beside the graph (`public/data/<site>/`), which `make web-data` writes from the store, the Parquet
 * streams beside it and the committed reports: the fields that are series, not graph (ADR-002), and the screens'
 * reads of a whole file. Each file is fetched once per page.
 */

/** The bundle the campus screens read. */
export const SITE = "qa-doh-campus";

const files = new Map<string, Promise<unknown>>();

async function fetchJson(name: string, site: string): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(new URL(`data/${site}/${name}`, document.baseURI), { signal: AbortSignal.timeout(LOAD_TIMEOUT_MS) });
  } catch (cause) {
    if (!navigator.onLine) throw new DataError("offline", "You are offline, and Barid has no building data saved yet.", { cause });
    throw new DataError("unreachable", unreachableText(), { cause });
  }
  if (!response.ok) throw new DataError("unreachable", `Barid could not load ${name} (HTTP ${String(response.status)}).`);
  try {
    return await response.json();
  } catch (cause) {
    throw new DataError("invalid", `${name} is not valid JSON.`, { cause });
  }
}

/** A file of a site's bundle (the campus's unless told otherwise), as JSON; a failed fetch is forgotten so the next read tries again. */
export function bundleFile(name: string, site: string = SITE): Promise<unknown> {
  const key = `${site}/${name}`;
  let pending = files.get(key);
  if (!pending) {
    pending = fetchJson(name, site);
    pending.catch(() => files.delete(key));
    files.set(key, pending);
  }
  return pending;
}

// --- Shaping the files into fields ----------------------------------------------------------------------------------

type Json = Record<string, unknown>;

function record(value: unknown, what: string): Json {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error(`${what} is not a map`);
  return value as Json;
}

function list(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) throw new Error(`${what} is not a list`);
  return value;
}

const isReading = (v: unknown): v is number | null => v === null || (typeof v === "number" && Number.isFinite(v));

/** `hourly.json`: the streams hour by hour from `start`; every stream has one reading or null per hour. */
export function seriesOf(json: unknown): Series {
  const { start, hours, step, streams } = record(json, "hourly.json");
  if (typeof start !== "string" || Number.isNaN(new Date(start).getTime())) throw new Error("hourly.json has no start instant");
  if (typeof hours !== "number" || !Number.isInteger(hours) || hours < 1) throw new Error("hourly.json has no hour count");
  if (step !== "PT1H") throw new Error(`hourly.json steps by ${String(step)}, not one hour`);
  const out: Series["streams"] = {};
  for (const [id, values] of Object.entries(record(streams, "hourly.json streams"))) {
    const readings = list(values, `stream ${id}`);
    if (readings.length !== hours || !readings.every(isReading)) throw new Error(`stream ${id} does not have one reading per hour`);
    out[id] = readings;
  }
  return { start, hours, step, streams: out };
}

/**
 * `series.json`: the site calendar's kind of each day, with each meter's cooling that day by what it meters. A day
 * comes from the calendar; a meter's day outside it is left out.
 */
export function dailyOf(json: unknown): DailyEnergy {
  const file = record(json, "series.json");
  const days = new Map<string, EnergyDay>();
  for (const entry of list(file.calendar, "series.json calendar")) {
    const [day, type] = list(entry, "a calendar day");
    if (typeof day !== "string" || typeof type !== "string") throw new Error("a calendar day is not [day, kind]");
    days.set(day, { day, day_type: type, kwh: {} });
  }
  if (days.size === 0) throw new Error("series.json has no calendar");
  for (const value of list(file.meters, "series.json meters")) {
    const meter = record(value, "a meter");
    const targets = list(meter.targets, `the targets of ${String(meter.id)}`);
    // A meter on one thing: its id is what the day's figure is about.
    if (targets.length !== 1 || typeof targets[0] !== "string") continue;
    const target = targets[0];
    for (const point of list(meter.days, `the days of ${String(meter.id)}`)) {
      const [day, kwh] = list(point, "a meter day");
      if (typeof day !== "string" || typeof kwh !== "number") throw new Error(`a day of ${String(meter.id)} is not [day, kWh]`);
      const entry = days.get(day);
      if (entry) entry.kwh[target] = kwh;
    }
  }
  return days;
}

type BundleShape<K extends DatasetField> = (json: unknown) => Dataset[K];

/** The fields a bundle file serves, each shaped from the file its registry entry names. */
export const BUNDLE_READ: { [K in DatasetField]?: BundleShape<K> } = { series: seriesOf, daily: dailyOf };

/** Reads each field whose registry entry is a bundle file. */
export function bundleReader({ read = bundleFile, registry = FIELDS }: { read?: (name: string) => Promise<unknown>; registry?: FieldRegistry } = {}): FieldReader {
  return async <K extends DatasetField>(field: K): Promise<Dataset[K]> => {
    const entry = registry[field];
    const shape = BUNDLE_READ[field];
    if (entry.origin !== "bundle" || !shape) throw new Error(`"${field}" has no bundle reader for the file its registry entry names.`);
    const json = await read(entry.file);
    try {
      return shape(json);
    } catch (cause) {
      throw new DataError("invalid", `${entry.file} does not make ${entry.label}.`, { cause });
    }
  };
}
