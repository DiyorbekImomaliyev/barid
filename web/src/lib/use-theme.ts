import { useSyncExternalStore } from "react";

function subscribe(cb: () => void) {
  const o = new MutationObserver(cb);
  o.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => {
    o.disconnect();
  };
}

/** The active theme; components that read tokens at runtime re-render when it changes. */
export function useThemeName(): string {
  return useSyncExternalStore(subscribe, () => document.documentElement.dataset.theme ?? "dark");
}

/** Settings, "Appearance": the one place the theme changes; the choice is kept in this browser. */
export function setThemeName(theme: "dark" | "light") {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem("barid-theme", theme);
  } catch {
    /* private mode: the choice lasts for this page only */
  }
}
