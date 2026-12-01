import { useSyncExternalStore } from "react";

/**
 * The first-run tour and the one-time hints share one small store. The tour is shown once per browser
 * (`barid.tour.v1`); `?tour=1` forces it and `?tour=0` suppresses it, and hints, for this page load (stable photographs).
 * A later "what is new" tour reuses the same component with its own key (`barid.tour.v2`) and its own steps.
 */
export const TOUR_KEY = "barid.tour.v1";
const HINT_KEY = (id: string) => `barid.hint.${id}.v1`;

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
  /** The open step, or null when the tour is closed. */
  step: number | null;
  /** Set by `?tour=0`: no tour and no hints on this page load. */
  suppressed: boolean;
  /** Hints dismissed or used on this page load (also stored). */
  hints: Set<string>;
  version: number;
}

let state: State = { step: null, suppressed: false, hints: new Set(), version: 0 };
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

/**
 * Read once, on the first load: `tour=1` forces the tour (`tour=2` to `4` open that step, for photographs), `tour=0`
 * suppresses it; otherwise a browser that has not finished the tour sees it when it lands on Today.
 */
export function initTour(flag: string | null, onHome: boolean) {
  const n = Number(flag);
  if (flag === "0") emit({ suppressed: true, step: null });
  else if (Number.isInteger(n) && n >= 1 && n <= 4) emit({ suppressed: false, step: n - 1 });
  else if (!read(TOUR_KEY) && onHome) emit({ step: 0 });
}

export function startTour() {
  emit({ step: 0, suppressed: false });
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
