import { useSyncExternalStore } from "react";

/**
 * "Ask Barid" in the top bar opens the agent as the right dock on any page.
 * On Explore the dock already exists, so the same state selects its "Ask Barid" tab.
 */
let open = false;
const listeners = new Set<() => void>();

export function setAsk(next: boolean) {
  if (next === open) return;
  open = next;
  for (const l of listeners) l();
}

export function useAsk(): boolean {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => open,
  );
}
