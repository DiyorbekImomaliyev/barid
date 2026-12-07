import { useSyncExternalStore } from "react";

/**
 * The first-run tour and the one-time hints share one small store. The tour opens on the site's home with three ways in
 * ("start"); each choice opens a short path of steps on the screen it lands on. It is shown once per browser
 * (`barid.tour.v1`): Dismiss, Esc or Done ends it for good. `?tour=1` forces it, `?tour=why`, `saving` or `record` opens
 * that path (stable photographs), and `?tour=0` suppresses it, and hints, for this page load.
 */
export const TOUR_KEY = "barid.tour.v1";
const HINT_KEY = (id: string) => `barid.hint.${id}.v1`;

/** The start, and the three paths it offers. */
export type TourPath = "start" | "why" | "saving" | "record";
export const TOUR_PATHS: readonly TourPath[] = ["why", "saving", "record"];

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* private mode: remembered for this page load only */
  }
}

interface State {
  path: TourPath;
  /** The open step of the path, or null when the tour is closed. */
  step: number | null;
  /** The card the "why" path opens, as its Review route. */
  route: string | null;
  /** Set by `?tour=0`: no tour and no hints on this page load. */
  suppressed: boolean;
  /** Hints dismissed or used on this page load (also stored). */
  hints: Set<string>;
  version: number;
}

let state: State = { path: "start", step: null, route: null, suppressed: false, hints: new Set(), version: 0 };
/** The tour is offered once per page load, on the first visit to a home. */
let offered = false;
const listeners = new Set<() => void>();
const emit = (next: Partial<State>) => {
  state = { ...state, ...next, version: state.version + 1 };
  for (const l of listeners) l();
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};

export function useTourState(): State {
  return useSyncExternalStore(subscribe, () => state);
}

/** Read once, on the first load: `tour=1` forces the start, a path's name opens that path, `tour=0` suppresses it. */
export function initTour(flag: string | null) {
  if (flag === "0") {
    offered = true;
    emit({ suppressed: true, step: null });
  } else if (flag === "1") {
    offered = true;
    emit({ suppressed: false, path: "start", step: 0 });
  } else if (TOUR_PATHS.includes(flag as TourPath)) {
    offered = true;
    emit({ suppressed: false, path: flag as TourPath, step: 0 });
  }
}

/** A browser that has not finished the tour sees its start the first time it lands on a home in this page load. */
export function offerTour(onHome: boolean) {
  if (offered || !onHome || state.suppressed) return;
  offered = true;
  if (!tourFinished()) emit({ path: "start", step: 0 });
}

export function startTour() {
  offered = true;
  emit({ path: "start", step: 0, suppressed: false });
}
/** One of the three ways in, from its first step; the "why" path names the Review it opens. */
export function choosePath(path: Exclude<TourPath, "start">, route: string | null = null) {
  emit({ path, step: 0, route });
}
export function goStep(step: number) {
  emit({ step });
}
/** Dismiss, Esc or Done: the tour ends for good in this browser (never told again). */
export function endTour() {
  write(TOUR_KEY, "done");
  emit({ step: null });
}

export function tourFinished(): boolean {
  return read(TOUR_KEY) === "done";
}

/** A hint shows only after the tour is finished, while nothing else teaches, and until its first use. */
export function hintVisible(s: State, id: string): boolean {
  return !s.suppressed && s.step === null && tourFinished() && !s.hints.has(id) && read(HINT_KEY(id)) !== "done";
}

export function hintDone(id: string) {
  if (state.hints.has(id) && read(HINT_KEY(id)) === "done") return;
  write(HINT_KEY(id), "done");
  emit({ hints: new Set([...state.hints, id]) });
}
