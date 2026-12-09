import { useSyncExternalStore } from "react";

/**
 * What this viewer chose, kept in this browser only. Prices and units (Settings), the view
 * ("View as", the role menu) and the site last opened. None of it reaches the store or another viewer.
 */

/** Qatar's riyal is pegged to the US dollar at 3.64 (Qatar Central Bank). */
export const PEG = 3.64;

export type Currency = "QAR" | "USD";
export interface Prices {
  /** Money per kWh of plant electricity, in QAR; null keeps the store's illustrative rate. */
  tariff: number | null;
  currency: Currency;
}

export type Role = "fm" | "em" | "ce" | "auditor";
export type Site = "campus" | "hotel";

export const ROLES: { id: Role; name: string; short: string; home: string; homeName: string; site: Site }[] = [
  { id: "fm", name: "Facility manager", short: "FM", home: "/today", homeName: "Today", site: "campus" },
  { id: "em", name: "Energy manager", short: "EM", home: "/savings", homeName: "Savings", site: "campus" },
  { id: "ce", name: "Chief engineer", short: "CE", home: "/tonight", homeName: "Tonight, at the hotel", site: "hotel" },
  { id: "auditor", name: "Auditor", short: "AU", home: "/audit", homeName: "Audit", site: "campus" },
];

const FM = { id: "fm" as Role, name: "Facility manager", short: "FM", home: "/today", homeName: "Today", site: "campus" as Site };
export const roleOf = (id: Role) => ROLES.find((r) => r.id === id) ?? FM;

interface State {
  prices: Prices;
  role: Role;
  site: Site;
}

const KEY = "barid-prefs";
// US dollars by default, for readers who do not know the riyal; QAR is the other choice in Settings.
const DEFAULT: State = { prices: { tariff: null, currency: "USD" }, role: "fm", site: "campus" };

function load(): State {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return DEFAULT;
    const p = JSON.parse(raw) as Partial<State>;
    return {
      prices: {
        tariff: typeof p.prices?.tariff === "number" && p.prices.tariff > 0 ? p.prices.tariff : null,
        currency: p.prices?.currency === "QAR" ? "QAR" : "USD",
      },
      role: ROLES.find((r) => r.id === p.role)?.id ?? "fm",
      site: p.site === "hotel" ? "hotel" : "campus",
    };
  } catch {
    return DEFAULT;
  }
}

/** A link that names its site (`#/explore?site=hotel`) opens on it from the first render, before the shell's effect. */
function siteInUrl(): State["site"] | null {
  try {
    const site = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("site");
    return site === "hotel" || site === "campus" ? site : null;
  } catch {
    return null;
  }
}

let state: State = { ...load(), ...(siteInUrl() ? { site: siteInUrl() ?? "campus" } : {}) };
const listeners = new Set<() => void>();

function set(patch: Partial<State>) {
  state = { ...state, ...patch };
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    /* private mode: the choice lasts for this page only */
  }
  for (const l of listeners) l();
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

/** The view in force when a decision is made: Audit records it beside the decision (who, by role). */
export const currentRole = (): Role => state.role;
/** The site in force, for code that runs before the screens (`data/commands.ts`, `startForRoute`). */
export const currentSite = (): Site => state.site;
export const roleName = (r?: Role) => (r ? roleOf(r).name.toLowerCase() : "you");
/** The prices in force, for a file written outside a render (a work order saved from a message). */
export const currentPrices = (): Prices => state.prices;

export const usePrices = () => useSyncExternalStore(subscribe, () => state.prices);
export const useRole = () => useSyncExternalStore(subscribe, () => state.role);
export const useSite = () => useSyncExternalStore(subscribe, () => state.site);

export const setPrices = (p: Partial<Prices>) => {
  set({ prices: { ...state.prices, ...p } });
};
export const setRole = (role: Role) => {
  set({ role, site: roleOf(role).site });
};
export const setSite = (site: Site) => {
  if (site !== state.site) set({ site, ...(site === "hotel" ? { role: "ce" } : state.role === "ce" ? { role: "fm" } : {}) });
};
/** Settings, "Your copy": back to the store's rate, QAR, the facility manager's view. */
export const resetPrefs = () => {
  set(DEFAULT);
};
