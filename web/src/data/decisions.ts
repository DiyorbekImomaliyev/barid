import { useSyncExternalStore } from "react";

import { currentRole, type Role } from "@/data/prefs";

/** What the person decided in this session (approve or dismiss), shared by Review and Today. */
export interface Decision {
  kind: "approved" | "dismissed";
  at: Date;
  until?: string;
  reason?: string;
  /** The role the person was viewing as; Audit shows it. Never a personal name. */
  by?: Role;
}

let decisions = new Map<string, Decision>();
const listeners = new Set<() => void>();
const emit = () => {
  for (const l of listeners) l();
};

export function decide(id: string, d: Decision) {
  decisions = new Map(decisions).set(id, { ...d, by: d.by ?? currentRole() });
  emit();
}

export function undo(id: string) {
  const next = new Map(decisions);
  next.delete(id);
  decisions = next;
  emit();
}

/** Settings, "Your copy": forget every decision made in this browser, including those in its copy of the graph. */
export function resetDecisions() {
  decisions = new Map();
  emit();
  // The copy's module loads only now; a reset that fails is reported through `useYourCopy`.
  void import("@/data/commands").then((copy) => Promise.all([copy.forgetYourCopy(), copy.forgetYourCopy("qa-doh-hotel")]), () => undefined);
}

export function useDecisions(): Map<string, Decision> {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => decisions,
  );
}
