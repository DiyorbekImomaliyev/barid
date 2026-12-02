import { useSyncExternalStore } from "react";

/**
 * Ask Barid's state, shared by the top bar, the dock on any page and Explore's "Ask Barid" tab (one panel, never two):
 * whether it is open, what is typed in its search, and what it shows. What is typed and shown belongs to one site; the
 * panel on another site starts on its questions.
 */

/** A node the panel reads the graph around: a card, a piece of equipment, a finding or a room. */
export interface Subject {
  id: string;
  kind: "card" | "equipment" | "finding" | "room";
  title: string;
  /** Its primary label (AHU, Room, Fault, InboxItem), for the kind word. */
  label: string;
}

export type AskView = { kind: "home" } | { kind: "answer"; id: string } | { kind: "subject"; subject: Subject };

interface AskState {
  open: boolean;
  query: string;
  view: AskView;
  /** The site the query and the view belong to; null for the top bar's search, which any site takes. */
  site: string | null;
}

const HOME: AskView = { kind: "home" };
let state: AskState = { open: false, query: "", view: HOME, site: null };
const listeners = new Set<() => void>();

function update(next: Partial<AskState>) {
  state = { ...state, ...next };
  for (const l of listeners) l();
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function setAsk(next: boolean) {
  if (next !== state.open) update({ open: next });
}

export function useAsk(): boolean {
  return useSyncExternalStore(subscribe, () => state.open);
}

/** What the panel on `site` shows: the shared query and view when they are this site's, else its questions. */
export function useAskState(site: string): { query: string; view: AskView } {
  const current = useSyncExternalStore(subscribe, () => state);
  return current.site === null || current.site === site ? current : { query: "", view: HOME };
}

/** What the search box holds; typing goes back to the results. */
export function setAskQuery(site: string, query: string) {
  update({ query, view: HOME, site });
}

/** The top bar's search: open the panel on its results, on whichever site it shows. */
export function askSearch(query: string) {
  update({ open: true, query: query.trim(), view: HOME, site: null });
}

export function showAnswer(site: string, id: string) {
  update({ open: true, view: { kind: "answer", id }, site, query: state.site === site || state.site === null ? state.query : "" });
}

export function showSubject(site: string, subject: Subject) {
  update({ open: true, view: { kind: "subject", subject }, site, query: state.site === site || state.site === null ? state.query : "" });
}

/** Back to the questions, or to the results of what is typed. */
export function showHome() {
  update({ view: HOME });
}
