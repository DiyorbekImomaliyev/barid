import { DataError, unreachableText, type DataSource, type Dataset } from "@/data/source";

/**
 * The data states every screen handles, forced with `?state=` so each can be seen and tested:
 * - loading: the load never settles;
 * - empty: the load succeeds with no findings and no faults;
 * - error: the load fails and nothing is saved;
 * - stale: the data loaded, but the last refresh did not arrive in time;
 * - offline: the browser has no network and shows the data it has.
 */
export const FORCED_STATES = ["loading", "empty", "error", "stale", "offline"] as const;

export type ForcedState = (typeof FORCED_STATES)[number];

/** How current the data on screen is. */
export type DataHealth = "fresh" | "stale" | "offline";

export function forcedStateOf(params: URLSearchParams): ForcedState | null {
  const value = params.get("state");
  return FORCED_STATES.find((s) => s === value) ?? null;
}

/** The building with nothing to report: no open or past finding, no fault. */
export function withoutFindings(data: Dataset): Dataset {
  return { ...data, judgments: [], faults: [] };
}

const pending = new Promise<Dataset>(() => undefined);

function unreachable(): Promise<Dataset> {
  const failed = Promise.reject(new DataError("unreachable", unreachableText()));
  // React reads the rejection when a screen renders; until then it is not an unhandled one.
  failed.catch(() => undefined);
  return failed;
}

/** The source as the forced state shows it; with no forced state, the source itself. */
export function forceState(source: DataSource, state: ForcedState | null): DataSource {
  switch (state) {
    case "loading":
      return { load: () => pending };
    case "error":
      return { load: unreachable };
    case "empty":
      return { load: async () => withoutFindings(await source.load()) };
    case "stale":
    case "offline":
    case null:
      return source;
  }
}

export function healthOf(state: ForcedState | null, online: boolean): DataHealth {
  if (state === "stale") return "stale";
  if (state === "offline" || !online) return "offline";
  return "fresh";
}
