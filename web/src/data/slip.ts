import type { CampusState } from "@/data/campus";
import { day } from "@/lib/format";

/** The finding that says the 26 °C hold for empty classrooms stopped working, and the fix it undoes. */
export const STOPPED = "J-e8ced5148a09";
export const HOLD_FIX = "J-7f84b3687828";

/** "Stopped working on 21 Dec", or null when the fix still works. */
export function stoppedOf(cs: CampusState): { id: string; since: string } | null {
  const f = cs.findings.find((x) => x.id === STOPPED && x.group === "needs-you");
  return f?.firstSeen ? { id: f.id, since: day(f.firstSeen) } : null;
}
