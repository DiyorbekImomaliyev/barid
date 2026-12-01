import { useSyncExternalStore } from "react";

/** True while the media query matches. */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (cb) => {
      const m = matchMedia(query);
      m.addEventListener("change", cb);
      return () => {
        m.removeEventListener("change", cb);
      };
    },
    () => matchMedia(query).matches,
  );
}

/** The dock is docked from the desktop breakpoint; below that it is an overlay sheet. */
export const DOCKED = `(min-width: ${getComputedStyle(document.documentElement).getPropertyValue("--breakpoint-desktop").trim()})`;
