import { FileText } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { SavingsChart } from "@/components/savings-chart";
import { StoreMoney } from "@/components/finding-card";
import { FileChip, StoreQueryChip } from "@/components/query-chip";
import { Disclosure, Pop } from "@/components/ui/popover";
import { SCREEN_READS } from "@/data/fields/registry";
import { READS, wholeNote, type Coverage, type Fix, type FixSeries, type Measure, type MeterName, type Plan, type SavingsData } from "@/data/fields/savings";
import type { Proofs } from "@/data/fields/today";
import { cn } from "@/lib/cn";
import { dayYear, int, isoDay, one, signed } from "@/lib/format";

const NBSP = " ";

const PILL = "inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 whitespace-nowrap text-text";

/**
 * The verdict word exactly as the store recorded it, and the meter it was reached on, in a neutral pill (never a status
 * colour); its reason one click away. Naming the meter keeps it apart from the real-meter line under it: "Verified on the
 * unit's meter" beside "…, on real meters: range includes zero" reads as two measurements, not one contradiction.
 */
function VerdictPill({ verdict, reason, meter }: { verdict: string | null; reason: string | null; meter: MeterName }) {
  const said = verdict ? `${verdict.charAt(0).toUpperCase()}${verdict.slice(1).replace(/_/g, " ")}` : "No verdict";
  const word = verdict ? `${said} on ${meter.words.endsWith("(whole building)") ? "the building meter" : "the unit's meter"}` : said;
  if (!reason)
    return (
      <span data-verdict={verdict ?? "none"} className={PILL}>
        {word}
      </span>
    );
  return (
    <Pop
      label={`Why ${said.toLowerCase()}`}
      trigger={
        <button type="button" data-verdict={verdict ?? "none"} className={cn(PILL, "hover:bg-hover data-[state=open]:bg-accent-subtle")}>
          {word}
        </button>
      }
    >
      <p className="text-text">{reason}</p>
    </Pop>
  );
}

/** "41,471 to 44,813", the likely range of a saving in kWh of electricity. */
const range = (low: number, high: number) => `${signed(low)} to ${signed(high)}`;

/**
 * The one line a meter gets when its range calibrated on real meters includes zero, and behind it the range, what it
 * is calibrated on and where it comes from. That range is not the verdict's, which the twin's no-fix units calibrate.
 */
function RealMeterLine({ m, units, proofs, meter }: { m: Pick<Measure, "realIncludesZero" | "realLow" | "realHigh">; units: number | null; proofs: Proofs; meter: string }) {
  if (!m.realIncludesZero || m.realLow === null || m.realHigh === null) return null;
  return (
    <Disclosure summary={<span data-real-meters="">{meter}, on real meters: range includes zero</span>} buttonClassName="type-copy-13">
      <div data-real-meters-detail="" className="mt-1 flex flex-col gap-2 pl-4.5">
        <p className="type-copy-13 text-text-2">
          <span className="tabular text-text">{signed(m.realLow)}</span> to <span className="tabular text-text">{signed(m.realHigh)}</span>
          {NBSP}kWh, calibrated on {units === null ? "real meters" : <span className="tabular">{int(units)} real meters</span>} whose baseline meets
          Guideline 14. On a real building a saving this size could not be told from a normal year.
        </p>
        {proofs.source ? <FileChip file={SCREEN_READS.proofs.file} source={proofs.source} reproduce={proofs.reproduce} licence={proofs.licence} label="Real meters" /> : null}
      </div>
    </Disclosure>
  );
}

/** The window as the plan words it, one stretch of the year a line: "break 07:00-15:00". */
const stretches = (window: string | null) => (window ? window.split(", ").map((w) => `${w.charAt(0).toUpperCase()}${w.slice(1)}`) : []);

const words = (id: string) => id.replace(/_/g, " ");

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-text-2">{term}</dt>
      <dd className="min-w-0 text-text">{children}</dd>
    </>
  );
}

const span = (s: [string, string] | null) => (s ? `${dayYear(isoDay(s[0]))} to ${dayYear(isoDay(s[1]))}` : "–");

/** How often the range held with no change made, on the plan's own no-fix units and on real meters. */
function CoverageWords({ fix, coverage }: { fix: Fix; coverage: Coverage }) {
  const own = coverage.placebo;
  return (
    <>
      {words(fix.plan.intervalMethod ?? "none")}
      {own ? (
        <>
          : the range held the true saving of zero on <span className="tabular">{int(own.covered)}</span> of <span className="tabular">{int(own.units)}</span> no-fix units (
          <span className="tabular">{one(own.pct)}</span>
          {NBSP}%)
        </>
      ) : null}
      {coverage.real ? (
        <>
          ; on <span className="tabular">{int(coverage.real.units)}</span> real meters, <span className="tabular">{one(coverage.real.pct)}</span>
          {NBSP}% (target {String(coverage.targetPct)}
          {NBSP}%)
        </>
      ) : null}
      .
    </>
  );
}

/** The plan, as it was frozen when the fix was approved: opens on demand. */
function PlanDetails({ fix, coverage }: { fix: Fix; coverage: Coverage }) {
  const p: Plan = fix.plan;
  return (
    <Disclosure
      className="flex flex-col"
      summary={
        <span data-plan-summary>
          The plan, frozen at approval
        </span>
      }
    >
      <dl data-plan={fix.id} className="mt-2 grid grid-cols-[minmax(0,9rem)_1fr] gap-x-6 gap-y-2 type-copy-13 max-tablet:grid-cols-1 max-tablet:gap-y-0.5">
        <Row term="Meter">
          {fix.meter.words} <span className="type-mono-12 text-text-2">{fix.meter.id}</span>
        </Row>
        <Row term="Baseline">{span(p.baseline)}</Row>
        <Row term="Reporting">{span(p.reporting ?? [fix.from, fix.to])}</Row>
        <Row term="Window">
          <ul className="flex flex-col">
            {stretches(p.window ?? fix.window).map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </Row>
        <Row term="Model">
          {p.model ?? "–"}
          {p.features.length > 0 ? <span className="block text-text-2">Uses {p.features.join("; ")}.</span> : null}
        </Row>
        <Row term="Range">
          <CoverageWords fix={fix} coverage={coverage} />
        </Row>
        <Row term="Frozen">
          {p.frozenAt ? `${dayYear(p.frozenAt)}, ` : ""}version {p.version === null ? "–" : String(p.version)}, digest <span className="type-mono-12">{p.digest ?? "–"}</span>
        </Row>
      </dl>
    </Disclosure>
  );
}

/**
 * One measured fix: the saving in kWh of electricity and its range, what it is measured on, the verdict as recorded,
 * the same measurement at the whole building, the plan and the year. What explains a figure opens on a click.
 */
export function FixCard({ fix, series, coverage, data }: { fix: Fix; series: FixSeries | undefined; coverage: Coverage; data: SavingsData }) {
  const { whole } = fix;
  return (
    <li data-fix={fix.id} className="flex flex-col gap-4 rounded-(--radius-md) border border-border bg-surface p-5 max-tablet:p-4">
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h3 className="type-label-14 text-text">{fix.title}</h3>
          <VerdictPill verdict={fix.verdict} reason={fix.reason} meter={fix.meter} />
        </div>
        <p className="type-copy-12 text-text-2">{span([fix.from, fix.to])}</p>
        <p data-headline={fix.id} data-headline-fact="saved" data-headline-kwh={fix.kwh} className="flex flex-wrap items-baseline gap-x-2 gap-y-0">
          <span data-headline-value className="type-heading-24 text-text tabular">
            {int(fix.kwh)}
            {NBSP}kWh
          </span>
          <span data-headline-frame className="type-copy-14 text-text-2">
            electricity saved{series ? ` over ${String(series.days.length)} measured days` : ""}
          </span>
        </p>
        <p data-range className="type-copy-13 text-text-2">
          likely <span className="tabular text-text">{range(fix.low, fix.high)}</span>
          {NBSP}kWh{fix.pct === null ? "" : <> · <span className="tabular text-text">{one(fix.pct)}</span>{NBSP}% of its cooling</>}
          {fix.qar === null ? null : (
            <>
              {" · about "}
              <StoreMoney kwh={fix.kwh} qar={fix.qar} />
            </>
          )}
        </p>
        <RealMeterLine m={fix} units={coverage.realRangeUnits} proofs={data.proofsFigures} meter={fix.meter.words} />
      </div>

      {whole ? (
        <div data-whole={fix.id} className="flex flex-col gap-1 border-t border-border-subtle pt-3">
          <p className="type-copy-13 text-text">
            {whole.meter.words} meter: <span className="tabular">{signed(whole.kwh)}</span>
            {NBSP}kWh
            {whole.low !== null && whole.high !== null ? (
              <>
                {" · likely "}
                <span className="tabular">{range(whole.low, whole.high)}</span>
              </>
            ) : (
              " · no calibrated range"
            )}
            {whole.verdict ? <> · {whole.verdict.replace(/_/g, " ")}</> : null}
          </p>
          <Disclosure summary="Why the numbers differ" buttonClassName="type-copy-13">
            <p data-whole-note className="mt-1 pl-4.5 type-copy-13 text-text-2">
              {wholeNote(fix, whole)}
            </p>
          </Disclosure>
          <RealMeterLine m={whole} units={coverage.realRangeUnits} proofs={data.proofsFigures} meter={whole.meter.words} />
        </div>
      ) : null}

      {series ? <SavingsChart fix={fix} series={series} /> : null}
      <PlanDetails fix={fix} coverage={coverage} />
      <div className="flex flex-wrap items-center gap-2">
        <Link
          to={`/savings?report=${encodeURIComponent(fix.id)}`}
          data-report-link={fix.id}
          className="inline-flex h-6 items-center gap-1.5 rounded-(--radius-sm) border border-border px-2 type-copy-12 text-text-2 hover:border-border-strong hover:bg-hover hover:text-text"
        >
          <FileText aria-hidden className="size-(--icon-sm)" />
          Measurement report
        </Link>
        <StoreQueryChip query={READS.outcomes} params={{ limit: 50 }} label="The result" run={data.runs.outcomes} />
      </div>
    </li>
  );
}
