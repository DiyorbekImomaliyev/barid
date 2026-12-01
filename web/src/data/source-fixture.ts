import { composeSource, type FieldReader } from "@/data/fields/compose";
import { ALL_FIXTURES } from "@/data/fields/registry";
import { DataError, LOAD_TIMEOUT_MS, unreachableText, type DataSource, type Dataset, type DatasetField } from "@/data/source";
import type { Fault, Rule } from "@/data/types";

/**
 * The fixture source: every field read from a JSON file under `public/fixtures/` (fetched, never bundled), or from a
 * generated sample for what the stores do not hold yet. Screens fed by it show the "Sample" pill.
 */

type ReadJson = <T>(file: string) => Promise<T>;

interface FaultsFile {
  faults: Fault[];
  rules: Rule[];
}

const READ: { [K in DatasetField]: (json: ReadJson) => Promise<Dataset[K]> } = {
  meta: (json) => json("meta.json"),
  campus: (json) => json("campus.json"),
  faults: async (json) => (await json<FaultsFile>("faults.json")).faults,
  rules: async (json) => (await json<FaultsFile>("faults.json")).rules,
  judgments: (json) => json("judgments.json"),
  interventions: (json) => json("interventions.json"),
  evidence: (json) => json("evidence.json"),
  series: (json) => json("series-dec-2025.json"),
  daily: (json) => json("daily.json"),
  mv: (json) => json("mv-daily.json"),
  hotel: async () => (await import("@/data/hotel-sample")).sampleHotel(),
  annotations: async () => (await import("@/data/samples")).SAMPLE_ANNOTATIONS,
};

export interface FixtureOptions {
  /** Where the fixture files are served, relative to the page. */
  base?: string;
  fetch?: typeof globalThis.fetch;
  timeoutMs?: number;
  /** Whether the browser reports a network; decides between "offline" and "unreachable" when a fetch fails. */
  online?: () => boolean;
}

/** Reads each fixture file once per load, so two fields from one file cost one request. */
function jsonReader({
  base = "./fixtures/",
  fetch = globalThis.fetch.bind(globalThis),
  timeoutMs = LOAD_TIMEOUT_MS,
  online = () => navigator.onLine,
}: FixtureOptions): ReadJson {
  const files = new Map<string, Promise<unknown>>();
  const read = async (file: string): Promise<unknown> => {
    let res: Response;
    try {
      res = await fetch(`${base}${file}`, { signal: AbortSignal.timeout(timeoutMs) });
    } catch (cause) {
      if (!online()) throw new DataError("offline", "You are offline, and Barid has no building data saved yet.", { cause });
      throw new DataError("unreachable", unreachableText(timeoutMs), { cause });
    }
    if (!res.ok) throw new DataError("unreachable", `Barid could not load ${file} (HTTP ${String(res.status)}).`);
    try {
      return await res.json();
    } catch (cause) {
      throw new DataError("invalid", `${file} is not valid JSON.`, { cause });
    }
  };
  return <T>(file: string) => {
    let pending = files.get(file);
    if (!pending) {
      pending = read(file);
      files.set(file, pending);
    }
    return pending as Promise<T>;
  };
}

export function fixtureReader(options: FixtureOptions = {}): FieldReader {
  const json = jsonReader(options);
  return <K extends DatasetField>(field: K) => READ[field](json);
}

export function fixtureSource(options: FixtureOptions = {}): DataSource {
  return {
    // A fresh reader per load: a retry after a failure fetches again instead of replaying the failure.
    load: () => composeSource({ fixture: fixtureReader(options) }, ALL_FIXTURES).load(),
  };
}
