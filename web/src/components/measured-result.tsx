import { FileChip, StoreQueryChip } from "@/components/query-chip";
import { StoreMoney } from "@/components/finding-card";
import type { Measured, Outcome, Proofs, Read } from "@/data/fields/today";
import { SCREEN_READS } from "@/data/fields/registry";
import { dayYear, int, isoDay, one } from "@/lib/format";
import type { RunResult } from "@/relate/types";
import { shownWorkOrder } from "@/data/contract";

/** The verdict word exactly as the store recorded it, in a neutral pill: never a status colour. */
function VerdictPill({ verdict }: { verdict: string | null }) {
  return (
    <span data-verdict={verdict ?? "none"} className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 text-text">
      {verdict ? `${verdict.charAt(0).toUpperCase()}${verdict.slice(1)}` : "No verdict"}
    </span>
  );
}

/** The estimate as a dot, its range as a bar, and a 1 px line at zero, so a range that crosses zero shows it. */
function RangeBar({ o }: { o: Outcome }) {
  const low = o.low ?? o.kwh;
  const high = o.high ?? o.kwh;
  const min = Math.min(0, low);
  const max = Math.max(0, high);
  const pad = (max - min) * 0.08 || 1;
  const x = (v: number) => `${String(((v - min + pad) / (max - min + 2 * pad)) * 100)}%`;
  return (
    <div
      role="img"
      aria-label={`Best estimate ${int(o.kwh)} kWh; ${String(o.levelPct)} % range ${int(low)} to ${int(high)} kWh; zero marked.`}
      className="relative h-4 w-full"
    >
      <span className="absolute inset-y-0 w-px bg-border-strong" style={{ left: x(0) }} />
      <span className="absolute top-1.5 h-1 rounded-(--radius-full) bg-text-3" style={{ left: x(low), right: `calc(100% - ${x(high)})` }} />
      <span className="absolute top-1 size-2 -translate-x-1/2 rounded-(--radius-full) bg-text" style={{ left: x(o.kwh) }} />
    </div>
  );
}

/** One measured work order: what it was, its verdict and the store's reason, the saving and its range, honestly. */
function OutcomeBlock({ m, o, run, card }: { m: Measured; o: Outcome; run: RunResult; card: string }) {
  const period = o.from && o.to ? `${dayYear(isoDay(o.from))} to ${dayYear(isoDay(o.to))}` : null;
  return (
    <li className="flex flex-col gap-2 border-t border-border-subtle py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="type-label-13 text-text">{m.workOrder.title ?? shownWorkOrder(m.workOrder.id)}</span>
        <VerdictPill verdict={o.verdict} />
      </div>
      <p className="type-copy-12 text-text-2">
        {[shownWorkOrder(m.workOrder.id), o.meter ? `meter ${o.meter}` : null, period].filter(Boolean).join(" · ")}
      </p>
      {o.verdictReason ? <p className="type-copy-13 text-text">{o.verdictReason}</p> : null}
      <p className="flex flex-wrap items-baseline gap-x-1.5 type-copy-13 text-text-2">
        <span className="type-label-14 text-text tabular">{int(o.kwh)}</span>
        kWh of electricity, {String(o.levelPct)}&nbsp;% range <span className="tabular text-text">{o.low === null ? "–" : int(o.low)}</span> to{" "}
        <span className="tabular text-text">{o.high === null ? "–" : int(o.high)}</span>
        <StoreMoney kwh={o.kwh} qar={o.qar} className="type-copy-12 text-text-3" />
      </p>
      <RangeBar o={o} />
      <p className="type-copy-12 text-text-2">
        {o.calibrated ? "Range calibrated on real meters." : "Guideline 14's own range, not yet calibrated on real meters."}
        {o.simulated && o.trueInInterval !== null
          ? o.trueInInterval
            ? " Simulated: the true saving lies inside this range."
            : " Simulated: the true saving lies outside this range."
          : ""}
        {o.savedPct !== null ? ` ${one(o.savedPct)}\u00a0% of the meter's cooling.` : ""}
      </p>
      <StoreQueryChip query={SCREEN_READS.measured.query} params={{ card }} label="The result" run={run} className="w-fit" />
    </li>
  );
}

/** How often the range held on real meters with no change made, from `proofs.json`. */
function Coverage({ proofs }: { proofs: Proofs }) {
  return (
    <section aria-label="How far a range holds" className="flex flex-col gap-2 rounded-(--radius-md) border border-border-subtle p-3">
      <h3 className="type-label-13 text-text-2">How far a range holds</h3>
      <p className="type-copy-13 text-text">
        On <span className="tabular">{int(proofs.units)}</span> real chilled-water meters with no change made, the {String(proofs.levelPct)}&nbsp;% range held
        the true saving of zero for <span className="tabular">{int(proofs.covered)}</span> (<span className="tabular">{one(proofs.coveragePct)}</span>&nbsp;%,
        likely <span className="tabular">{one(proofs.coverageRange[0])}</span> to <span className="tabular">{one(proofs.coverageRange[1])}</span>&nbsp;%). The
        target is {String(proofs.targetPct)}&nbsp;%.
      </p>
      {proofs.withinTarget ? null : <p className="type-copy-12 text-text-2">Below the target, so read a range as a guide, not a guarantee.</p>}
      <FileChip file={SCREEN_READS.proofs.file} source={proofs.source} reproduce={proofs.reproduce} licence={proofs.licence} label="Real meters" />
    </section>
  );
}

/**
 * The Measured stage: what the card's own work order has measured (nothing until the site team applies it), the
 * results already measured for the same place, each with its verdict as the store recorded it, and how far a range
 * holds on real meters. Every word about a verdict comes from the data.
 */
export function MeasuredPanel({
  card,
  measured,
  run,
  proofs,
  workOrder,
  watched = false,
}: {
  card: string;
  measured: readonly Measured[];
  run: RunResult;
  proofs: Read<Proofs>;
  workOrder: string;
  /** No meter sees the card's place, so its work is watched on the finding instead of measured. */
  watched?: boolean;
}) {
  const own = measured.find((m) => m.own);
  const earlier = measured.filter((m) => !m.own && m.outcome);
  const ownOutcome = own?.outcome ?? null;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="type-heading-20 text-text">{ownOutcome ? `Measured: ${ownOutcome.verdict ?? "no verdict"}` : "Not measured yet"}</h2>
        <p className="type-copy-13 text-text-2">
          {ownOutcome
            ? `Work order ${workOrder}, measured on the building meter.`
            : `Work order ${workOrder} is ${own?.workOrder.status ?? "not opened yet"}. ${
                watched
                  ? "No meter sees this place, so once the site team applies it Barid watches whether the finding stops."
                  : "Barid measures the saving on the building meter once the site team applies it."
              }`}
        </p>
      </div>
      {own && ownOutcome ? (
        <ul>
          <OutcomeBlock m={own} o={ownOutcome} run={run} card={card} />
        </ul>
      ) : null}
      {earlier.length ? (
        <section aria-label="Measured before on this place" className="flex flex-col gap-1">
          <h3 className="type-label-13 text-text-2">Measured before on this place</h3>
          <ul>
            {earlier.map((m) => (m.outcome ? <OutcomeBlock key={m.workOrder.id} m={m} o={m.outcome} run={run} card={card} /> : null))}
          </ul>
        </section>
      ) : null}
      {proofs.phase === "ready" ? (
        <Coverage proofs={proofs.value} />
      ) : proofs.phase === "error" ? (
        <p role="alert" className="type-copy-12 text-text-2">
          {proofs.error.message}
        </p>
      ) : null}
    </div>
  );
}
