import { Link } from "react-router";

import type { CampusState } from "@/data/campus";
import { STOPPED, stoppedOf } from "@/data/slip";

/**
 * The fix that stopped working, said once wherever its saving shows (Savings' fix row, the record):
 * since when and where, in rooms, with the way to the finding.
 */
export function StoppedLine({ cs, from, className }: { cs: CampusState; from: "savings" | "record"; className?: string }) {
  const stopped = stoppedOf(cs);
  const f = cs.findings.find((x) => x.id === STOPPED);
  if (!stopped || !f) return null;
  const zones = new Set(f.zones);
  const rooms = cs.data.campus.rooms.filter((r) => zones.has(r.zone)).length;
  return (
    <span className={className}>
      Stopped working on <span className="tabular">{stopped.since}</span> in <span className="tabular">{rooms}</span> rooms.{" "}
      <Link to={`/findings/${stopped.id}/review${from === "savings" ? "?from=savings" : ""}`} className="text-accent underline underline-offset-2">
        Review
      </Link>
    </span>
  );
}
