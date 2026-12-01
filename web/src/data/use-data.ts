import { createContext, use, useContext, useEffect, useLayoutEffect, useSyncExternalStore } from "react";

import { FieldsInUse } from "@/data/fields/in-use";
import { fixtureFields } from "@/data/fields/registry";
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

/** The fields read by what is mounted now (the screen and the shell around it). */
export const fieldsInUse = new FieldsInUse();

function useDataValue(): DataValue {
  const value = useContext(DataContext);
  if (!value) throw new Error("useData needs a DataProvider above it.");
  return value;
}

/**
 * The only way a view reads data: name the fields it reads and get exactly those. Suspends until the load settles
 * and throws its error to the nearest boundary. The fields are held while the caller is mounted, which is what
 * the "Sample" pill reads.
 */
export function useData<K extends DatasetField>(fields: readonly K[]): Pick<Dataset, K> {
  const data = use(useDataValue().dataset);
  const onScreen = useContext(ScreenContext);
  const key = fields.join(" ");
  useEffect(() => fieldsInUse.hold(key ? (key.split(" ") as DatasetField[]) : []), [key]);
  useLayoutEffect(() => {
    if (onScreen) setReady(true);
  }, [onScreen]);
  return data;
}

/** Whether the data on screen is current, late (stale) or the last saved copy while offline. */
export function useDataHealth(): DataHealth {
  return useDataValue().health;
}

/** The fixture-served fields that what is on screen reads, in registry order; empty when every one is real. */
export function useSampleFields(): DatasetField[] {
  return fixtureFields(useSyncExternalStore(fieldsInUse.subscribe, fieldsInUse.snapshot));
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
