import { factorsOf } from "@/data/fields/about";
import { bundleFile } from "@/data/fields/bundle";

/**
 * Cooling to electricity, as the site's data states it. The meters count chilled water (kWh of cooling); every energy
 * figure a person reads is the electricity the plant used to make it: the plant's kW per ton of refrigeration, read from
 * the manifest's impact assumptions (`factorsOf`), over the kWh of cooling in a ton-hour.
 */

/** kWh of cooling in one ton-hour of refrigeration: the unit's definition (one ton is 3.51685 kW). */
export const KWH_PER_TON_HOUR = 3.51685;

/** Plant electricity per kWh of cooling for a manifest; null when it does not state the plant's kW per ton. */
export function perCoolingOf(manifest: unknown): number | null {
  const plant = factorsOf(manifest)?.plantKwPerTr?.value;
  return plant ? plant / KWH_PER_TON_HOUR : null;
}

const read = new Map<string, Promise<number | null>>();

/** The site's factor, read once per page from the manifest its bundle already serves. */
export function perCooling(site: string): Promise<number | null> {
  let pending = read.get(site);
  if (!pending) {
    pending = bundleFile("manifest.json", site).then(perCoolingOf);
    pending.catch(() => read.delete(site));
    read.set(site, pending);
  }
  return pending;
}
