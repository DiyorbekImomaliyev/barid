import { useEffect, useSyncExternalStore } from "react";

import { SITE } from "@/data/fields/bundle";
import { HOTEL_SITE } from "@/data/hotel";
import { copyNames } from "@/relate/protocol";

/**
 * Which sites' copies hold decisions made in this browser, for Settings. Settings opens no copy of the graph, so it
 * reads the small record each copy keeps beside it in the origin-private file system (`changed`: a command was applied
 * since the copy was made), plus the commands applied in this page to a copy kept in memory only. Forgetting resets
 * each copy that holds some, which returns its cards to Barid's data.
 */

export const SITES = [SITE, HOTEL_SITE] as const;

/** Sites whose copy took a command in this page; a copy in memory only has no record to read. */
let here = new Set<string>();
/** What the records said at the last read, joined with `here`. */
let kept: readonly string[] | null = null;
const listeners = new Set<() => void>();
const emit = () => {
  for (const l of listeners) l();
};

/** A command was applied to a site's copy in this page (`decideOn`). */
export function decidedOn(site: string): void {
  if (here.has(site)) return;
  here = new Set(here).add(site);
  void refresh();
}

async function recorded(site: string): Promise<boolean> {
  try {
    const root = await navigator.storage.getDirectory();
    const file = await (await root.getFileHandle(copyNames(site).record)).getFile();
    return (JSON.parse(await file.text()) as { changed?: boolean }).changed === true;
  } catch {
    return false;
  }
}

async function refresh(): Promise<void> {
  const found = await Promise.all(SITES.map(async (site) => here.has(site) || (await recorded(site))));
  kept = SITES.filter((_, i) => found[i]);
  emit();
}

/** The sites whose copies hold decisions made in this browser; null until read. */
export function useKeptDecisions(): readonly string[] | null {
  useEffect(() => {
    void refresh();
  }, []);
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => kept,
  );
}

/** A site's copy was reset (Reset beside "Your copy"): nothing made here is kept for it now. */
export function forgotten(site: string): void {
  here = new Set([...here].filter((s) => s !== site));
  void refresh();
}

/** Settings, "Your copy": reset every copy that holds decisions made here; their cards go back to Barid's data. */
export async function forgetDecisions(sites: readonly string[]): Promise<void> {
  const { forgetYourCopy } = await import("@/data/commands");
  await Promise.all(sites.map((site) => forgetYourCopy(site)));
  here = new Set([...here].filter((site) => !sites.includes(site)));
  await refresh();
}
