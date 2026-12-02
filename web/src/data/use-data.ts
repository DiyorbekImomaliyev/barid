import { createContext, use, useContext, useLayoutEffect, useSyncExternalStore } from "react";

import type { Dataset, DatasetField } from "@/data/source";
import type { DataHealth } from "@/data/states";

export interface DataValue {
  /** The one load every screen reads; React `use()` suspends on it. */
  dataset: Promise<Dataset>;
  health: DataHealth;
}

export const DataContext = createContext<DataValue | null>(null);

/** True inside the screen's own region: a read there means the screen's figures are being drawn. */
export const ScreenContext = createContext(false);

function useDataValue(): DataValue {
  const value = useContext(DataContext);
  if (!value) throw new Error("useData needs a DataProvider above it.");
  return value;
}

/**
 * The only way a view reads data: name the fields it reads and get exactly those. Suspends until the load settles
 * and throws its error to the nearest boundary.
 */
export function useData<K extends DatasetField>(fields: readonly K[]): Pick<Dataset, K> {
  const data = use(useDataValue().dataset);
  for (const field of fields) if (!(field in data)) throw new Error(`The dataset has no "${field}" field.`);
  const onScreen = useContext(ScreenContext);
  useLayoutEffect(() => {
    if (onScreen) setReady(true);
  }, [onScreen]);
  return data;
}

/** Whether the data on screen is current, late (stale) or the last saved copy while offline. */
export function useDataHealth(): DataHealth {
  return useDataValue().health;
}

/**
 * `data-ready` on the app root: "true" once a screen has drawn figures from the data, "false" while a screen's code
 * is still loading. Browser tests wait on it instead of sleeping.
 */
export function setReady(ready: boolean) {
  const root = document.getElementById("root");
  if (root) root.dataset.ready = String(ready);
}

let generation = 0;
const retryListeners = new Set<() => void>();

/** Load the data again from the start; every screen remounts on the new load. */
export function retryData() {
  generation += 1;
  for (const l of retryListeners) l();
}

export function useLoadGeneration(): number {
  return useSyncExternalStore(
    (l) => {
      retryListeners.add(l);
      return () => {
        retryListeners.delete(l);
      };
    },
    () => generation,
  );
}

export function useOnline(): boolean {
  return useSyncExternalStore(
    (l) => {
      window.addEventListener("online", l);
      window.addEventListener("offline", l);
      return () => {
        window.removeEventListener("online", l);
        window.removeEventListener("offline", l);
      };
    },
    () => navigator.onLine,
  );
}
